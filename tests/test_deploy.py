"""Tests for tools/deploy.py: upload rules, settings checks, and a full deploy
against a simulated AWS (no real AWS calls)."""

import importlib.util
import io
import sys
import zipfile
from pathlib import Path

import pytest
from botocore.exceptions import ClientError, WaiterError

# tools/ isn't a package, so load deploy.py from its path. It must be registered in
# sys.modules before running, because @dataclass looks its module up there.
_spec = importlib.util.spec_from_file_location(
    "deploy", Path(__file__).resolve().parent.parent / "tools" / "deploy.py")
deploy = importlib.util.module_from_spec(_spec)
sys.modules["deploy"] = deploy
_spec.loader.exec_module(deploy)


# ------------------------------------------------------------------ upload rules
@pytest.mark.parametrize("key, expected", [
    ("assets/css/main.3f9a1c2b7d.css", "public, max-age=31536000, immutable"),
    ("assets/js/main.0123456789.js", "public, max-age=31536000, immutable"),
    ("index.html", "public, max-age=0, must-revalidate"),
    ("projects/index.html", "public, max-age=0, must-revalidate"),
    ("sitemap.xml", "public, max-age=0, must-revalidate"),
    ("assets/img/og-card.png", "public, max-age=86400"),
])
def test_cache_control(key, expected):
    assert deploy.cache_control_for(key) == expected


@pytest.mark.parametrize("key, expected", [
    ("index.html", "text/html; charset=utf-8"),
    ("assets/js/main.0123456789.js", "text/javascript; charset=utf-8"),
    ("assets/img/favicon.svg", "image/svg+xml"),
    ("robots.txt", "text/plain; charset=utf-8"),
])
def test_content_type(key, expected):
    assert deploy.content_type_for(key) == expected


def test_plan_sync_uploads_changes_assets_first_and_deletes_stale():
    local = {"index.html": "a", "assets/css/main.new1234567.css": "b", "robots.txt": "same"}
    remote = {"index.html": "old", "assets/css/main.old1234567.css": "x", "robots.txt": "same"}
    uploads, deletes = deploy.plan_sync(local, remote)
    assert uploads == ["assets/css/main.new1234567.css", "index.html"]  # CSS before the page using it
    assert deletes == ["assets/css/main.old1234567.css"]


# ------------------------------------------------------------------ settings
def write(tmp_path, text):
    p = tmp_path / "params.yaml"
    p.write_text(text, encoding="utf-8")
    return p


BASE = "stack_name: site\ncontact_to_email: a@b.co\ncontact_from_email: a@b.co\n"


def test_config_without_domain_is_valid(tmp_path):
    cfg = deploy.load_config(write(tmp_path, BASE))
    params = {p["ParameterKey"]: p["ParameterValue"] for p in deploy.stack_parameters(cfg)}
    assert params["DomainName"] == "" and params["CertificateArn"] == "" and params["IncludeWww"] == "true"


@pytest.mark.parametrize("extra, error", [
    ("domain_name: me.com\n", "certificate_arn is required"),
    ("domain_name: https://me.com\ncertificate_arn: arn:aws:acm:us-east-1:1:certificate/x\n", "bare domain"),
    ("domain_name: me.com\ncertificate_arn: arn:aws:acm:eu-west-1:123456789012:certificate/x\n", "us-east-1"),
])
def test_config_rejects_bad_domain_settings(tmp_path, extra, error):
    with pytest.raises(deploy.DeployError, match=error):
        deploy.load_config(write(tmp_path, BASE + extra))


def test_config_missing_file_and_fields(tmp_path):
    with pytest.raises(deploy.DeployError, match="not found"):
        deploy.load_config(tmp_path / "nope.yaml")
    with pytest.raises(deploy.DeployError, match="contact_to_email"):
        deploy.load_config(write(tmp_path, "stack_name: site\ncontact_from_email: a@b.co\n"))


# ------------------------------------------------------------------ simulated AWS
OUTPUTS = {
    "SiteUrl": "https://d1234abcd.cloudfront.net",
    "BucketName": "site-bucket-123",
    "DistributionId": "E2ABC",
    "DistributionDomainName": "d1234abcd.cloudfront.net",
    "ContactEndpoint": "https://abc123.lambda-url.us-east-1.on.aws/",
    "ContactFunctionName": "site-contact",
}


class Waiter:
    def __init__(self, log, name):
        self.log, self.name = log, name

    def wait(self, **kwargs):
        self.log.append(("wait", self.name))


class FakeCFN:
    def __init__(self, log, exists):
        self.log, self.exists = log, exists

    def describe_stacks(self, StackName):
        if not self.exists:
            raise ClientError({"Error": {"Code": "ValidationError",
                                         "Message": f"Stack with id {StackName} does not exist"}}, "DescribeStacks")
        return {"Stacks": [{"StackStatus": "CREATE_COMPLETE",
                            "Outputs": [{"OutputKey": k, "OutputValue": v} for k, v in OUTPUTS.items()]}]}

    def create_stack(self, **kw):
        self.log.append(("create_stack", kw))
        self.exists = True

    def update_stack(self, **kw):
        self.log.append(("update_stack", kw))

    def get_waiter(self, name):
        return Waiter(self.log, name)


class FailingCFN(FakeCFN):
    """A create that fails and is deleted: only the stack ID still finds its events."""
    def create_stack(self, **kw):
        return {"StackId": "arn:stack/site/123"}

    def get_waiter(self, name):
        class W:
            def wait(self, **kw):
                raise WaiterError(name, "terminal failure", {})
        return W()

    def describe_stack_events(self, StackName):
        if StackName != "arn:stack/site/123":
            raise ClientError({"Error": {"Code": "ValidationError", "Message": "does not exist"}},
                              "DescribeStackEvents")
        return {"StackEvents": [{"LogicalResourceId": "Distribution", "ResourceStatus": "CREATE_FAILED",
                                 "ResourceStatusReason": "Your account must be verified"}]}


class FakeLambda:
    def __init__(self, log):
        self.log = log

    def update_function_code(self, **kw):
        self.log.append(("update_function_code", kw))

    def get_waiter(self, name):
        return Waiter(self.log, name)


class FakeS3:
    def __init__(self, log, existing):
        self.log, self.existing = log, existing

    def get_paginator(self, name):
        existing = self.existing

        class P:
            def paginate(self, Bucket):
                return [{"Contents": [{"Key": k, "ETag": f'"{v}"'} for k, v in existing.items()]}]
        return P()

    def put_object(self, **kw):
        self.log.append(("put_object", kw))

    def delete_objects(self, **kw):
        self.log.append(("delete_objects", kw))


class FakeCloudFront:
    def __init__(self, log):
        self.log = log

    def create_invalidation(self, **kw):
        self.log.append(("create_invalidation", kw))


class FakeSES:
    def __init__(self, verified=None):
        self.verified = verified   # None means every address is verified

    def get_identity_verification_attributes(self, Identities):
        ok = self.verified is None or Identities[0] in self.verified
        return {"VerificationAttributes": {Identities[0]: {"VerificationStatus": "Success" if ok else "Pending"}}}


class FakeSTS:
    def get_caller_identity(self):
        return {"Account": "123456789012", "Arn": "arn:aws:sts::123456789012:assumed-role/Admin/me"}


class FakeSession:
    def __init__(self, stack_exists=False, s3_existing=None):
        self.log = []
        self.clients = {
            "cloudformation": FakeCFN(self.log, stack_exists),
            "lambda": FakeLambda(self.log),
            "s3": FakeS3(self.log, s3_existing or {}),
            "cloudfront": FakeCloudFront(self.log),
            "ses": FakeSES(),
            "sts": FakeSTS(),
        }

    def client(self, name):
        return self.clients[name]

    def calls(self, name):
        return [kw for op, kw in self.log if op == name]


CFG = deploy.Config(stack_name="site", contact_to_email="a@b.co", contact_from_email="a@b.co")


def test_first_deploy_end_to_end(tmp_path):
    session = FakeSession(stack_exists=False)
    result = deploy.run(CFG, session, assume_yes=True, dist=tmp_path / "dist")

    # 1. stack created with the template, IAM capability and no domain
    create = session.calls("create_stack")[0]
    assert create["Capabilities"] == ["CAPABILITY_IAM"] and create["OnFailure"] == "DELETE"
    assert {"ParameterKey": "DomainName", "ParameterValue": ""} in create["Parameters"]
    assert ("wait", "stack_create_complete") in session.log

    # 2. the real Lambda code was uploaded as app.py
    code = session.calls("update_function_code")[0]
    assert code["FunctionName"] == "site-contact"
    assert zipfile.ZipFile(io.BytesIO(code["ZipFile"])).namelist() == ["app.py"]

    # 3. every built file uploaded with correct headers; the site points at the live URLs
    puts = {kw["Key"]: kw for kw in session.calls("put_object")}
    assert "index.html" in puts and "contact/index.html" in puts
    assert puts["index.html"]["CacheControl"] == "public, max-age=0, must-revalidate"
    assert puts["index.html"]["ContentType"] == "text/html; charset=utf-8"
    css = next(k for k in puts if k.endswith(".css"))
    assert puts[css]["CacheControl"].endswith("immutable")
    home = puts["index.html"]["Body"].decode("utf-8")
    assert 'href="https://d1234abcd.cloudfront.net/"' in home            # canonical uses live URL
    contact = puts["contact/index.html"]["Body"].decode("utf-8")
    assert 'data-endpoint="https://abc123.lambda-url.us-east-1.on.aws/"' in contact  # form enabled
    keys = [kw["Key"] for kw in session.calls("put_object")]
    assert keys.index(css) < keys.index("index.html")                    # assets before pages

    # 4. cache invalidated, and the result reports the live URL
    inv = session.calls("create_invalidation")[0]
    assert inv["DistributionId"] == "E2ABC" and inv["InvalidationBatch"]["Paths"]["Items"] == ["/*"]
    assert result["site_url"] == "https://d1234abcd.cloudfront.net"


def test_redeploy_uploads_only_changes_and_deletes_stale(tmp_path):
    first = FakeSession(stack_exists=True)
    deploy.run(CFG, first, assume_yes=True, dist=tmp_path / "dist")
    already = {kw["Key"]: deploy.hashlib.md5(kw["Body"]).hexdigest() for kw in first.calls("put_object")}
    already["old/page.html"] = "deadbeef"   # something no longer in the build

    second = FakeSession(stack_exists=True, s3_existing=already)
    result = deploy.run(CFG, second, assume_yes=True, skip_infra=True, dist=tmp_path / "dist")
    assert second.calls("put_object") == []                    # nothing changed
    assert result["deleted"] == 1
    assert second.calls("delete_objects")[0]["Delete"]["Objects"] == [{"Key": "old/page.html"}]
    assert second.calls("update_stack") == [] and second.calls("update_function_code") == []


def test_dry_run_changes_nothing(tmp_path):
    session = FakeSession(stack_exists=True)
    deploy.run(CFG, session, dry_run=True, dist=tmp_path / "dist")
    changing = {"create_stack", "update_stack", "update_function_code", "put_object",
                "delete_objects", "create_invalidation"}
    assert not [op for op, _ in session.log if op in changing]


def test_dry_run_of_new_stack(tmp_path):
    result = deploy.run(CFG, FakeSession(stack_exists=False), dry_run=True, dist=tmp_path / "dist")
    assert result == {"dry_run": True, "new_stack": True}


def test_failed_create_reports_the_real_reason(tmp_path):
    session = FakeSession(stack_exists=False)
    session.clients["cloudformation"] = FailingCFN(session.log, False)
    with pytest.raises(deploy.DeployError, match="Distribution: Your account must be verified"):
        deploy.run(CFG, session, assume_yes=True, dist=tmp_path / "dist")


def test_warns_when_recipient_not_verified(tmp_path, capsys):
    cfg = deploy.Config(stack_name="site", contact_to_email="me@inbox.co", contact_from_email="a@b.co")
    session = FakeSession(stack_exists=True)
    session.clients["ses"] = FakeSES(verified={"a@b.co"})
    deploy.run(cfg, session, dry_run=True, dist=tmp_path / "dist")
    out = capsys.readouterr().out
    assert "me@inbox.co (where messages are delivered) is not verified" in out
    assert "a@b.co is not verified" not in out


def test_refuses_without_confirmation_when_not_interactive(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with pytest.raises(deploy.DeployError, match="--yes"):
        deploy.run(CFG, FakeSession(), dist=tmp_path / "dist")
