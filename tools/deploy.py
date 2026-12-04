"""One-command deployment of the website to AWS.

    python tools/deploy.py --dry-run     show what would happen, change nothing
    python tools/deploy.py               deploy (asks for confirmation)
    python tools/deploy.py --skip-infra  content-only update: rebuild + upload, no stack changes

Steps:
  1. sanity checks: AWS identity, settings file, SES sender verified
  2. create/update the CloudFormation stack (infra/template.yaml) and read its outputs
  3. upload the real contact-form code to the Lambda
  4. build the site in strict mode with the live URL + contact endpoint, then check every link
  5. upload changed files to S3 with the right Content-Type and Cache-Control; delete stale files
  6. invalidate the CloudFront cache and print the live URL

Settings come from infra/params.yaml (git-ignored); see infra/params.example.yaml.
Everything runs in us-east-1, because CloudFront certificates must live there.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import mimetypes
import re
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from portfolio import DIST_DIR  # noqa: E402
from portfolio.build import build  # noqa: E402
from portfolio.linkcheck import check  # noqa: E402

REGION = "us-east-1"
TEMPLATE = ROOT / "infra" / "template.yaml"
LAMBDA_SOURCE = ROOT / "lambda" / "contact" / "app.py"
DEFAULT_CONFIG = ROOT / "infra" / "params.yaml"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".xml": "application/xml",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".pdf": "application/pdf",
}
FINGERPRINTED = re.compile(r"\.[0-9a-f]{10}\.(css|js)$")  # e.g. main.3f9a1c2b7d.css


class DeployError(RuntimeError):
    pass


# ------------------------------------------------------------------ settings
@dataclass
class Config:
    stack_name: str
    contact_to_email: str
    contact_from_email: str
    domain_name: str = ""
    include_www: bool = True
    certificate_arn: str = ""
    hosted_zone_id: str = ""
    aws_profile: str = ""


def load_config(path: Path) -> Config:
    if not path.is_file():
        raise DeployError(f"settings file not found: {path}\n"
                          f"  copy infra/params.example.yaml to infra/params.yaml and fill it in")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    missing = [k for k in ("stack_name", "contact_to_email", "contact_from_email") if not raw.get(k)]
    if missing:
        raise DeployError(f"{path.name}: missing required setting(s): {', '.join(missing)}")
    cfg = Config(
        stack_name=str(raw["stack_name"]),
        contact_to_email=str(raw["contact_to_email"]),
        contact_from_email=str(raw["contact_from_email"]),
        domain_name=str(raw.get("domain_name") or "").strip().lower(),
        include_www=bool(raw.get("include_www", True)),
        certificate_arn=str(raw.get("certificate_arn") or "").strip(),
        hosted_zone_id=str(raw.get("hosted_zone_id") or "").strip(),
        aws_profile=str(raw.get("aws_profile") or "").strip(),
    )
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,127}", cfg.stack_name):
        raise DeployError("stack_name may only contain letters, digits and hyphens, and must start with a letter")
    if cfg.domain_name.startswith(("http://", "https://", "www.")):
        raise DeployError("domain_name must be the bare domain, e.g. shaileshdwivedi.com (no https://, no www.)")
    if cfg.domain_name and not cfg.certificate_arn:
        raise DeployError("certificate_arn is required when domain_name is set (request one in ACM, us-east-1)")
    if cfg.certificate_arn and not cfg.certificate_arn.startswith(f"arn:aws:acm:{REGION}:"):
        raise DeployError(f"certificate_arn must be an ACM certificate in {REGION} (CloudFront requirement)")
    return cfg


def stack_parameters(cfg: Config) -> list[dict]:
    values = {
        "DomainName": cfg.domain_name,
        "IncludeWww": "true" if cfg.include_www else "false",
        "CertificateArn": cfg.certificate_arn,
        "HostedZoneId": cfg.hosted_zone_id,
        "ContactToEmail": cfg.contact_to_email,
        "ContactFromEmail": cfg.contact_from_email,
    }
    return [{"ParameterKey": k, "ParameterValue": v} for k, v in values.items()]


# ------------------------------------------------------------------ upload rules (pure, unit-tested)
def content_type_for(key: str) -> str:
    ext = Path(key).suffix.lower()
    return CONTENT_TYPES.get(ext) or mimetypes.guess_type(key)[0] or "application/octet-stream"


def cache_control_for(key: str) -> str:
    if FINGERPRINTED.search(key):
        return "public, max-age=31536000, immutable"   # name changes whenever content changes
    if key.endswith((".html", ".xml", ".txt")):
        return "public, max-age=0, must-revalidate"    # always revalidated: deploys show at once
    return "public, max-age=86400"                      # stable names (favicon, social card)


def local_files(dist: Path) -> dict[str, Path]:
    return {p.relative_to(dist).as_posix(): p for p in sorted(dist.rglob("*")) if p.is_file()}


def md5_of(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def plan_sync(local: dict[str, str], remote: dict[str, str]) -> tuple[list[str], list[str]]:
    """local/remote map key -> MD5 (remote = S3 ETag of single-part uploads).

    Returns (uploads, deletes). Pages are uploaded after assets, so a page never
    goes live before the CSS/JS it points to.
    """
    changed = [k for k, md5 in local.items() if remote.get(k) != md5]
    uploads = sorted(changed, key=lambda k: (k.endswith(".html"), k))
    deletes = sorted(k for k in remote if k not in local)
    return uploads, deletes


# ------------------------------------------------------------------ AWS steps
def _is_missing_stack(err) -> bool:
    return "does not exist" in str(err)


def stack_outputs(cfn, stack_name: str) -> dict | None:
    from botocore.exceptions import ClientError
    try:
        stack = cfn.describe_stacks(StackName=stack_name)["Stacks"][0]
    except ClientError as err:
        if _is_missing_stack(err):
            return None
        raise
    status = stack["StackStatus"]
    if status == "ROLLBACK_COMPLETE":
        raise DeployError(f"stack {stack_name} is in ROLLBACK_COMPLETE (a failed first create).\n"
                          f"  Delete it in the CloudFormation console, fix the cause shown there, and re-run.")
    return {o["OutputKey"]: o["OutputValue"] for o in stack.get("Outputs", [])} | {"_status": status}


def _failure_reasons(cfn, stack_name: str) -> list[str]:
    try:
        events = cfn.describe_stack_events(StackName=stack_name)["StackEvents"]
    except Exception:
        return []
    return [f"{e['LogicalResourceId']}: {e.get('ResourceStatusReason', '')}"
            for e in events if e["ResourceStatus"].endswith("FAILED")][:8]


def deploy_stack(cfn, cfg: Config, dry_run: bool) -> dict:
    from botocore.exceptions import ClientError, WaiterError
    existing = stack_outputs(cfn, cfg.stack_name)
    action = "update" if existing else "create"
    print(f"[stack] {action} '{cfg.stack_name}'"
          + (f" for {cfg.domain_name}" if cfg.domain_name else " (no custom domain: free *.cloudfront.net address)"))
    if dry_run:
        return existing or {}

    args = dict(StackName=cfg.stack_name, TemplateBody=TEMPLATE.read_text(encoding="utf-8"),
                Parameters=stack_parameters(cfg), Capabilities=["CAPABILITY_IAM"],
                Tags=[{"Key": "project", "Value": "portfolio-website"}])
    try:
        if existing:
            resp = cfn.update_stack(**args)
        else:
            resp = cfn.create_stack(OnFailure="DELETE", **args)  # a failed first attempt cleans itself up
    except ClientError as err:
        if "No updates are to be performed" in str(err):
            print("[stack] already up to date")
            return stack_outputs(cfn, cfg.stack_name)
        raise DeployError(f"CloudFormation refused the {action}: {err}") from err

    print("[stack] waiting for AWS (a new CloudFront distribution typically takes 5-15 minutes)...")
    waiter = cfn.get_waiter("stack_update_complete" if existing else "stack_create_complete")
    try:
        waiter.wait(StackName=cfg.stack_name, WaiterConfig={"Delay": 15, "MaxAttempts": 160})
    except WaiterError as err:
        # A failed create is deleted, and a deleted stack can only be looked up by its ID
        reasons = _failure_reasons(cfn, (resp or {}).get("StackId") or cfg.stack_name)
        raise DeployError(f"stack {action} failed:\n  - " + "\n  - ".join(reasons or [str(err)])) from err
    print(f"[stack] {action} complete")
    return stack_outputs(cfn, cfg.stack_name)


def lambda_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(LAMBDA_SOURCE, "app.py")
    return buf.getvalue()


def update_lambda(lam, function_name: str, dry_run: bool) -> None:
    print(f"[lambda] upload contact-form code to {function_name}")
    if dry_run:
        return
    lam.update_function_code(FunctionName=function_name, ZipFile=lambda_zip())
    lam.get_waiter("function_updated_v2").wait(FunctionName=function_name)


def ses_verified(ses, email: str) -> bool:
    # An address is usable if the address itself or its domain is verified in SES
    identities = [email, email.split("@", 1)[-1]]
    attrs = ses.get_identity_verification_attributes(Identities=identities)["VerificationAttributes"]
    return any(attrs.get(i, {}).get("VerificationStatus") == "Success" for i in identities)


def sync_bucket(s3, bucket: str, dist: Path, dry_run: bool) -> tuple[int, int]:
    remote = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            remote[obj["Key"]] = obj["ETag"].strip('"')
    files = local_files(dist)
    uploads, deletes = plan_sync({k: md5_of(p) for k, p in files.items()}, remote)
    print(f"[s3] {len(files)} files built: {len(uploads)} to upload, "
          f"{len(files) - len(uploads)} unchanged, {len(deletes)} stale to delete")
    if dry_run:
        return len(uploads), len(deletes)
    for key in uploads:
        s3.put_object(Bucket=bucket, Key=key, Body=files[key].read_bytes(),
                      ContentType=content_type_for(key), CacheControl=cache_control_for(key))
    for i in range(0, len(deletes), 1000):
        s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in deletes[i:i + 1000]]})
    return len(uploads), len(deletes)


def invalidate(cf, distribution_id: str, dry_run: bool) -> None:
    print(f"[cloudfront] invalidate cache of {distribution_id}")
    if dry_run:
        return
    cf.create_invalidation(DistributionId=distribution_id, InvalidationBatch={
        "Paths": {"Quantity": 1, "Items": ["/*"]},
        "CallerReference": f"deploy-{time.time():.0f}",
    })


# ------------------------------------------------------------------ orchestration
def run(cfg: Config, session, dry_run: bool = False, skip_infra: bool = False,
        assume_yes: bool = False, dist: Path = DIST_DIR) -> dict:
    sts = session.client("sts")
    identity = sts.get_caller_identity()
    print(f"[aws] account {identity['Account']} as {identity['Arn']} (region {REGION})")

    ses = session.client("ses")
    if not ses_verified(ses, cfg.contact_from_email):
        print(f"[ses] WARNING: {cfg.contact_from_email} is not verified in SES ({REGION}).\n"
              f"       The site will deploy, but the contact form can't send email until you click\n"
              f"       the verification link AWS emailed you.")
    # New accounts start in the SES sandbox, which also only delivers TO verified addresses
    if cfg.contact_to_email != cfg.contact_from_email and not ses_verified(ses, cfg.contact_to_email):
        print(f"[ses] WARNING: {cfg.contact_to_email} (where messages are delivered) is not verified in SES.\n"
              f"       While your account is in the SES sandbox, messages to it are rejected.\n"
              f"       Verify it in the SES console (Identities > Create identity > Email address).")

    if not dry_run and not assume_yes:
        if not sys.stdin.isatty():
            raise DeployError("refusing to deploy without confirmation; re-run with --yes")
        answer = input(f"Deploy '{cfg.stack_name}' to AWS account {identity['Account']}? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            raise DeployError("cancelled")

    cfn = session.client("cloudformation")
    if skip_infra:
        outputs = stack_outputs(cfn, cfg.stack_name)
        if not outputs:
            raise DeployError(f"stack {cfg.stack_name} doesn't exist yet; run without --skip-infra first")
        print("[stack] skipped (--skip-infra)")
    else:
        outputs = deploy_stack(cfn, cfg, dry_run)

    if not outputs:  # dry run of a brand-new stack: nothing exists yet to compare against
        print("[dry-run] new stack: it would create S3, CloudFront, Lambda and IAM resources, then upload the site")
        result = build(out_dir=dist, strict=True, site_url="https://dry-run.cloudfront.net",
                       contact_endpoint="https://dry-run.lambda-url.us-east-1.on.aws/")
        print(f"[build] OK: {result['files']} files ({result['bytes'] / 1024:.0f} KB) would be uploaded")
        return {"dry_run": True, "new_stack": True}

    if not skip_infra:
        update_lambda(session.client("lambda"), outputs["ContactFunctionName"], dry_run)

    site_url = outputs["SiteUrl"]
    result = build(out_dir=dist, strict=True, site_url=site_url, contact_endpoint=outputs["ContactEndpoint"])
    problems = check(dist)
    if problems:
        raise DeployError("link check failed, nothing uploaded:\n  - " + "\n  - ".join(problems))
    print(f"[build] OK: {result['pages']} pages, {result['files']} files, all links valid")

    uploaded, deleted = sync_bucket(session.client("s3"), outputs["BucketName"], dist, dry_run)
    invalidate(session.client("cloudfront"), outputs["DistributionId"], dry_run)

    print("\n" + ("DRY RUN complete - nothing was changed." if dry_run else f"LIVE: {site_url}"))
    if cfg.domain_name and not cfg.hosted_zone_id:
        print(f"DNS: point {cfg.domain_name} (and www) at {outputs['DistributionDomainName']} "
              f"with your DNS provider (ALIAS/ANAME for the apex, CNAME for www).")
    return {"site_url": site_url, "uploaded": uploaded, "deleted": deleted, **outputs}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Deploy the website to AWS")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="settings file (default infra/params.yaml)")
    parser.add_argument("--profile", help="AWS CLI profile (overrides aws_profile in the settings file)")
    parser.add_argument("--dry-run", action="store_true", help="show what would happen; change nothing")
    parser.add_argument("--skip-infra", action="store_true", help="content-only update: rebuild + upload")
    parser.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    args = parser.parse_args(argv)
    try:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
        cfg = load_config(args.config)
        profile = args.profile or cfg.aws_profile or None
        session = boto3.Session(profile_name=profile, region_name=REGION)
        run(cfg, session, dry_run=args.dry_run, skip_infra=args.skip_infra, assume_yes=args.yes)
    except DeployError as err:
        print(f"\nDEPLOY STOPPED: {err}", file=sys.stderr)
        return 1
    except (BotoCoreError, ClientError) as err:
        hint = ""
        if "Token has expired" in str(err) or "SSO" in type(err).__name__ or "credentials" in str(err).lower():
            hint = "\n  Sign in first:  aws sso login --profile <your-profile>"
        print(f"\nAWS ERROR: {err}{hint}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
