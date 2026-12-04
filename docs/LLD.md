# Low-Level Design: Personal Website

| | |
|---|---|
| **Status** | All components implemented (60 tests passing) · CloudFormation template validated with cfn-lint · **Live on AWS** at https://d3grzrpp7aqb1x.cloudfront.net via `tools/deploy.py` |
| **Related** | [High-Level Design](HLD.md) · [README](../README.md) |

---

## 1. Repository layout

```
portfolio-site/
├── content/
│   └── profile.yaml            # ALL site content (single source of truth)
├── portfolio/                  # Python site generator (package)
│   ├── __init__.py             # project paths (ROOT, CONTENT_FILE, TEMPLATES_DIR, STATIC_DIR, DIST_DIR)
│   ├── __main__.py             # CLI: build | serve | check
│   ├── content.py              # load + validate + enrich YAML
│   ├── build.py                # render pages, fingerprint assets, sitemap/robots
│   ├── serve.py                # dev server + polling file watcher
│   └── linkcheck.py            # internal link/anchor checker for dist/
├── templates/                  # Jinja2 templates
│   ├── base.html               # layout: head/SEO, header/nav, footer, command palette
│   ├── index.html, projects.html, credentials.html, resume.html, contact.html, 404.html
│   ├── _icons.html             # inline SVG icon macro
│   └── _project_card.html      # shared project card partial
├── static/
│   ├── css/main.css            # design system + all styles (incl. print)
│   ├── js/theme.js             # pre-paint theme selection (blocking, tiny)
│   ├── js/main.js              # all interactions (deferred)
│   └── img/                    # favicon.svg, og-card.png
├── lambda/contact/app.py       # contact-form Lambda (Python 3.12)
├── infra/
│   ├── template.yaml           # CloudFormation: S3, CloudFront, Lambda, IAM, Route 53
│   └── params.example.yaml     # deploy settings template (params.yaml is git-ignored)
├── tools/
│   ├── deploy.py               # one-command AWS deploy (boto3)
│   └── make_og_card.py         # generates the 1200x630 social preview image
├── tests/                      # pytest suite
├── docs/                       # HLD.md, LLD.md, Word design document, Deployment Guide
└── .github/workflows/ci.yml    # CI: tests + build + link check + cfn-lint
```

## 2. Content model (`content/profile.yaml`)

Dates are strings in `"YYYY-MM"` or `"YYYY"` format, and `"present"` marks a current role. Fields marked **R** are required, and the build fails if they're missing.

| Path | Type | Notes |
|---|---|---|
| `site.url` **R** | string | Absolute base URL, used for canonical URLs, Open Graph, sitemap. The `example.com` placeholder blocks strict builds |
| `site.title` **R**, `site.description` **R** | string | Default `<title>` suffix and meta description |
| `site.locale` | string | Open Graph locale, e.g. `en_US` |
| `site.contact_endpoint` | string | Lambda Function URL. Empty → the contact page shows a LinkedIn fallback instead of a form |
| `person.name` **R**, `person.headline` **R**, `person.tagline` **R** | string | Hero content |
| `person.initials` | string | Logo mark / favicon text |
| `person.headline_tags[]` | string[] | Hero tag chips |
| `person.location`, `person.open_to` | string | |
| `person.about[]` | string[] | One entry per paragraph |
| `person.email`, `person.show_email` | string, bool | Email is only rendered when `show_email: true` |
| `person.links.{linkedin,github}` | URL | Used in nav, footer, JSON-LD `sameAs` |
| `stats[]` | `{value, label, suffix?}` | `value` may be a number or `auto_years`, `auto_roles`, `auto_certifications`, `auto_projects`, `auto_awards` |
| `capabilities[]` | `{title, icon, summary, items[]}` | `icon` is one of the `_icons.html` names |
| `domains[]` | `{name, detail}` | "Industries I've worked in" |
| `experience[]` | `{company R, logo_text?, roles[] R}` | Companies in display order (newest first) |
| `experience[].roles[]` | `{title R, start R, end, location?, client?, summary?}` | |
| `education[]` | `{school, degree, start, end, location?}` | |
| `projects[]` | `{title R, summary R, featured?, year?, metrics[]?, tags[]?, link?}` | `metrics[]` = `{value, label}` |
| `certifications[]` | `{name, issuer?, date?, highlight?}` | `highlight` puts it on the home page strip |
| `awards[]` | `{name, issuer, dates[], note?}` | Count = number of dates |
| `languages[]` | `{name, level}` | |
| `testimonials[]` | list | Reserved, hidden while empty |

### Derived fields (added by `content.load`)

| Field | Added to | Meaning |
|---|---|---|
| `start_label`, `end_label`, `duration`, `current` | each role | e.g. `"Jul 2022"`, `"Present"`, `"2 yrs 5 mos"` |
| `span_label`, `duration`, `current` | each company | Overall span across its roles |
| `years_label` | each education entry | `"2024 - 2026"` |
| `date_label` | each certification | `"Jan 2016"` or `""` |
| `date_labels`, `times` | each award | |
| `stats[]` (resolved) | root | `auto_*` replaced with numbers; entries with no value are dropped |
| `featured_projects` | root | Projects with `featured: true` |
| `career` | root | `{uptime, since, current_role, current_company}` for the hero terminal |

**Duration rule:** both ends of a range are counted, `months = (end - start) + 1`, to match LinkedIn. For example, Jul 2022 → Nov 2024 is 29 months, shown as "2 yrs 5 mos". Unit tests check these against the durations in the LinkedIn export.

## 3. Generator modules

### 3.1 `content.py`
| Function / class | Contract |
|---|---|
| `YearMonth.parse(value, field) -> YearMonth \| None` | Accepts `YYYY` or `YYYY-M(M)`; raises `ContentError` otherwise (4-digit year required, month 1–12) |
| `YearMonth.label()` / `.months_until(other)` | `"Jun 2026"` / month difference |
| `duration_label(months) -> str` | `"1 yr"`, `"6 mos"`, `"2 yrs 5 mos"` |
| `load(path, today=None) -> dict` | Read YAML → `_validate` → enrich → resolve stats. `today` is injectable for deterministic tests |
| `find_todos(node) -> list[str]` | Dotted paths of every string containing `TODO` (keys starting with `_` are ignored) |
| `ContentError(ValueError)` | Raised for any invalid content, with the field path in the message |

### 3.2 `build.py`
`build(out_dir=DIST_DIR, content_file=CONTENT_FILE, strict=False, contact_endpoint=None, site_url=None, today=None) -> dict`

1. `content.load()` (validation errors stop the build).
2. If `contact_endpoint` or `site_url` is given, it overrides `site.contact_endpoint` / `site.url`. The deploy step passes the stack's live values, so a strict build works on the `*.cloudfront.net` address before a custom domain exists.
3. Collect warnings: leftover `TODO`s, and the `example.com` domain. With `strict=True`, any warning raises `BuildError`.
4. Delete and recreate `out_dir` so stale pages can't survive.
5. `_fingerprint_assets(STATIC_DIR, out_dir/"assets")` copies static files and returns a manifest `{"css/main.css": "/assets/css/main.<sha256[:10]>.css", ...}`. Only `.css` and `.js` get hashed names, because the favicon and og image need stable URLs.
6. `_make_env()` creates the Jinja2 `Environment` with `autoescape` and `StrictUndefined` (a template typo fails the build instead of rendering blank). It provides the globals `asset(path)` and `absolute(path)`, and the filter `tojson_safe`, which escapes `</` so JSON can't close the script tag it's embedded in.
7. Render every entry in `PAGES` with context `{**content, page_url, page_label, nav, person_schema, build_year, build_time}`.
8. Write `sitemap.xml` (nav pages only) and `robots.txt`.
9. Return `{out_dir, pages, files, bytes, warnings}`.

**Page map (`PAGES`)**

| Template | Output | URL | In nav |
|---|---|---|---|
| index.html | index.html | `/` | ✓ |
| projects.html | projects/index.html | `/projects/` | ✓ |
| credentials.html | credentials/index.html | `/credentials/` | ✓ |
| resume.html | resume/index.html | `/resume/` | ✓ |
| contact.html | contact/index.html | `/contact/` | ✓ |
| 404.html | 404.html | `/404.html` | — (`noindex`) |

### 3.3 `linkcheck.py`
`check(dist) -> list[str]` parses every HTML file and checks every `href` and `src`:
- **Internal links** must be root-relative and point to an existing file, using the same `/x/` → `/x/index.html` rule as CloudFront.
- **Anchors** (`#id`, `/page/#id`) must match an element `id` on the target page.
- **External links** are syntax-checked only.

### 3.4 `serve.py`
A `ThreadingHTTPServer` serves `dist/` on `127.0.0.1:<port>`, and a daemon thread polls the modification times of `content/`, `templates/` and `static/` every second, rebuilding on change. If a rebuild fails, the server keeps serving the last good build and prints the error. A custom `send_error` serves `404.html` with status 404, matching CloudFront.

### 3.5 CLI (`python -m portfolio`)
| Command | Behaviour | Exit code |
|---|---|---|
| `build [--strict]` | Build into `dist/`, print size and warnings | 1 on `BuildError`/`ContentError` |
| `serve [--port 8000]` | Dev server with auto-rebuild | — |
| `check` | Build, then run the link checker | 1 if any link problem |

## 4. Templates and front end

### 4.1 Template structure
- `base.html` holds the `<head>`: title, description, canonical URL, Open Graph and Twitter tags, theme colours, the favicon, `main.<hash>.css`, a blocking `theme.js`, the deferred `main.<hash>.js` and the JSON-LD `Person` block. It also provides the skip link, the sticky header and nav (`aria-current` on the active page), the footer, and the command palette (`<dialog>` plus its JSON data block).
- Pages set `meta_description` before `{% extends %}`; `base.html` falls back to `site.description`.
- Optional fields are always read with `.get()`, because `StrictUndefined` makes a missing key an error.

### 4.2 CSS architecture (`main.css`)
- **Tokens:** CSS custom properties on `:root` (dark) and `:root[data-theme="light"]`, covering colours, fluid type sizes (`clamp()`), radii and easing.
- **Layout:** `.container` (max 1160px), CSS Grid for sections, with breakpoints at 960px, 860px (mobile nav) and 640px.
- **Overflow safety:** grid children get `min-width: 0` and long text gets `overflow-wrap: anywhere`, so nothing can push the page wider than a phone screen. Verified at 390px.
- **Motion:** `.reveal` fade-up and the counters; everything is turned off under `prefers-reduced-motion`. A `.no-js` fallback keeps content visible without JavaScript.
- **Print:** `@media print` hides the site chrome, switches to light colours, uses a 9.4pt font, and only blocks page breaks inside individual roles. The resume prints on 2 pages.

### 4.3 JavaScript (`theme.js`, `main.js`)

| Feature | Trigger / element | Notes |
|---|---|---|
| Theme | `theme.js` in `<head>` | Saved choice, else `prefers-color-scheme`; set before first paint (no flash). Removes `no-js` |
| Theme toggle | `[data-theme-toggle]` | Saves the choice to `localStorage` (wrapped in `try`, since storage can be blocked) |
| Mobile menu | `[data-menu-toggle]` | Toggles `.is-open` and keeps `aria-expanded` in sync |
| Reveal on scroll | `.reveal` + `IntersectionObserver` | Shows everything immediately under reduced motion or without IO support |
| Counters | `[data-count-to]` | The real number is already in the HTML; JS only animates it once |
| Project filter | `[data-filter-bar]`, `.project[data-tags]` | `aria-pressed` on chips; results announced via `aria-live` |
| Print | `[data-print]`, or `/resume/#print` | `window.print()` |
| Contact form | `[data-contact-form][data-endpoint]` | Native validation plus `aria-invalid`, then `fetch` POST with JSON; status announced via `aria-live` |
| Command palette | Ctrl/⌘+K, `/`, `[data-palette-open]` | Native `<dialog>`, multi-word matching, ↑/↓/Enter, `aria-activedescendant`, Esc/backdrop to close |

**CSP compatibility:** no inline event handlers, no `style=""` attributes and no inline executable scripts. The only inline `<script>` tags are non-executable data blocks (`application/ld+json`, `application/json`). `test_no_inline_scripts_or_styles` enforces this.

## 5. Contact API (`lambda/contact/app.py`)

**Endpoint:** Lambda Function URL, `AuthType: NONE`, called with `POST` and `Content-Type: application/json`.

**Request body**
```json
{ "name": "Ada Lovelace", "email": "ada@example.com", "message": "Hello...", "website": "" }
```

**Validation rules**

| Field | Rule |
|---|---|
| `name` | string, 1–100 chars after trim; CR/LF/tab collapsed (used in the subject) |
| `email` | string, 3–200 chars, `^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$`; CR/LF stripped (used in Reply-To) |
| `message` | string, 10–5000 chars |
| `website` | honeypot: must be empty, otherwise 200 is returned and the message is dropped |
| raw body | ≤ 20,000 bytes; base64 bodies are decoded when `isBase64Encoded` |

**Responses** (all JSON, with `Cache-Control: no-store`)

| Status | Body | When |
|---|---|---|
| 200 | `{"ok": true}` | Sent, or honeypot triggered |
| 204 | — | `OPTIONS` preflight |
| 400 | `{"error": "..."}` | Bad JSON or failed validation (message names the field) |
| 405 | `{"error": "Method not allowed."}` | Not POST/OPTIONS |
| 413 | `{"error": "Message too large."}` | Body over 20 KB |
| 500 | `{"error": "...isn't configured yet."}` | `CONTACT_TO`/`CONTACT_FROM` missing |
| 502 | `{"error": "Sorry - the message couldn't be sent right now."}` | SES error (details only in logs) |

**Email:** `ses.send_email` with Source `CONTACT_FROM`, To `CONTACT_TO`, Reply-To the visitor's address, subject `Website message from <name>` (max 200 chars), and a plain-text body with the message, sender IP and user agent.

**Testability:** `handler(event, context, ses=None)` accepts an injected SES client. The boto3 client is created lazily and reused across warm invocations.

## 6. AWS resources (`infra/template.yaml`)

Deployed as one CloudFormation stack in **us-east-1**.

**Parameters:** `DomainName` (optional), `IncludeWww` (default true), `CertificateArn` (must match `arn:aws:acm:us-east-1:...`; required only with a domain, enforced by a template Rule), `HostedZoneId` (optional), `ContactToEmail`, `ContactFromEmail`.

**Conditions:** `HasDomain`, `WithWww`, `WithDns`, `WithWwwDns`. Without a domain, the distribution has no aliases and uses the CloudFront default certificate, so the site is served at `https://<id>.cloudfront.net`. Adding the domain later is an in-place stack update.

| Logical ID | Type | Key configuration |
|---|---|---|
| `SiteBucket` | S3::Bucket | Block all public access, BucketOwnerEnforced, SSE-S3, versioning, old versions expire after 30 days, `Retain` on delete |
| `OriginAccessControl` | CloudFront::OriginAccessControl | sigv4, always sign, S3 |
| `SiteBucketPolicy` | S3::BucketPolicy | `s3:GetObject` for `cloudfront.amazonaws.com` only when `AWS:SourceArn` = this distribution |
| `UrlRewriteFunction` | CloudFront::Function | `cloudfront-js-2.0`, viewer-request: www → 301 apex; `/x/` → `/x/index.html`; `/x` → 301 `/x/` |
| `SecurityHeaders` | CloudFront::ResponseHeadersPolicy | HSTS 2y + subdomains + preload, nosniff, `X-Frame-Options: DENY`, Referrer-Policy, CSP (below), Permissions-Policy |
| `Distribution` | CloudFront::Distribution | With a domain: aliases (apex [+www]) and ACM certificate, TLSv1.2_2021 SNI; without: CloudFront default certificate. HTTP/2+3, IPv6, PriceClass_100, compression, Managed-CachingOptimized, 403/404 → `/404.html` (404) |
| `ApexRecordA/AAAA`, `WwwRecordA/AAAA` | Route53::RecordSet | Conditional on `HostedZoneId`; alias to CloudFront (`Z2FDTNDATAQYW2`) |
| `ContactFunctionRole` | IAM::Role | `AWSLambdaBasicExecutionRole` + `ses:SendEmail` limited by `ses:FromAddress` |
| `ContactLogGroup` | Logs::LogGroup | 30-day retention |
| `ContactFunction` | Lambda::Function | python3.12, **arm64**, 128 MB, 10 s timeout, env `CONTACT_TO`/`CONTACT_FROM`; placeholder inline code until the deploy step uploads `app.py` |
| `ContactFunctionUrl` | Lambda::Url | `AuthType NONE`; CORS: site origin(s) (the CloudFront address when there's no domain), POST, `content-type`, max-age 1 day |
| `ContactFunctionUrlPermission` / `ContactFunctionInvokePermission` | Lambda::Permission | Public `InvokeFunctionUrl`, and `InvokeFunction` with `InvokedViaFunctionUrl: true` |

**Outputs:** `SiteUrl`, `BucketName`, `DistributionId`, `DistributionDomainName`, `ContactEndpoint`, `ContactFunctionName`.

**Content-Security-Policy**
```
default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:;
font-src 'self'; connect-src 'self' https://*.lambda-url.<region>.on.aws;
form-action 'self'; frame-ancestors 'none'; base-uri 'self'; object-src 'none';
upgrade-insecure-requests
```

## 7. Caching strategy

| Object | Example key | Cache-Control (set at upload) | Why |
|---|---|---|---|
| Fingerprinted CSS/JS | `assets/css/main.3f9a1c2b7d.css` | `public, max-age=31536000, immutable` | The name changes whenever the content changes |
| HTML, XML, TXT | `index.html`, `sitemap.xml` | `public, max-age=0, must-revalidate` | Always revalidated, so a deploy shows immediately |
| Other static files | `assets/img/og-card.png` | `public, max-age=86400` | Stable URL, changes rarely |

After each upload, the deploy step invalidates the CloudFront cache with `/*` (one invalidation path, within the free 1,000 a month).

## 8. Deployment design

`tools/deploy.py` (boto3) deploys everything with one command: `python tools/deploy.py [--dry-run] [--skip-infra] [--yes] [--profile NAME]`. Settings come from `infra/params.yaml`. The step-by-step procedure is in the [Deployment Guide](Deployment_Guide.pdf).

```mermaid
sequenceDiagram
    participant D as deploy.py
    participant CFN as CloudFormation
    participant L as Lambda
    participant B as build()
    participant S3 as S3
    participant CF as CloudFront
    D->>CFN: create/update stack (params from infra/params.yaml), wait
    CFN-->>D: outputs (bucket, distribution, ContactEndpoint)
    D->>L: update_function_code(zip of lambda/contact/app.py), wait
    D->>B: build(strict=True, site_url=SiteUrl, contact_endpoint=ContactEndpoint), then link check
    D->>S3: upload changed files, assets before pages (MD5 vs ETag) with Content-Type + Cache-Control; delete stale keys
    D->>CF: create_invalidation("/*")
    D-->>D: print site URL
```

**Safety checks**

| Check | Behaviour |
|---|---|
| Settings validation | Required fields, stack-name format, bare domain, certificate required with a domain and in us-east-1 |
| Confirmation | Shows the AWS account and asks before changing anything; refuses without `--yes` when not run interactively |
| SES identities | Warns if the sender, or (because of the SES sandbox) the recipient, isn't verified |
| Failed first create | `OnFailure=DELETE` cleans up; the failure reasons are read from the deleted stack's events by stack ID |
| Broken build | Strict build and link check must pass before anything is uploaded |
| Dry run | `--dry-run` reports the planned stack action and file changes without making any |

**Deployment phases:** Phase A goes live with no domain on `https://<id>.cloudfront.net` (done: https://d3grzrpp7aqb1x.cloudfront.net). Phase B adds `domain_name`, `certificate_arn` and `hosted_zone_id` to the settings and runs the same command.

**Prerequisites:** an AWS CLI SSO profile (IAM Identity Center, no long-lived keys), and the SES sender and recipient verified. `infra/params.yaml` is git-ignored. Later: GitHub Actions deployment via OIDC role assumption, so no AWS keys are stored.

## 9. Testing strategy

| Suite | File | Covers |
|---|---|---|
| Content | `tests/test_content.py` | Date parsing and rejection, duration labels, LinkedIn-matching durations on the real profile, auto stats, required-field and end-before-start validation, TODO scan |
| Build (end-to-end) | `tests/test_build.py` | Every page written, **zero broken links**, fingerprinted assets, valid JSON-LD, **no inline scripts/styles (CSP)**, sitemap contents, **email not published**, contact form only when an endpoint is configured, strict build blocks the placeholder domain |
| Contact Lambda | `tests/test_contact_lambda.py` | Successful send (To/Reply-To/body), base64 bodies, honeypot, validation errors, **header-injection neutralised**, bad JSON / wrong method, SES failure → 502, missing configuration → 500 |
| Deploy | `tests/test_deploy.py` | Cache-Control and Content-Type rules, sync planning (assets first, stale deletes), settings validation, and full deploys against a **simulated AWS**: first deploy, redeploy uploading only changes, dry run changing nothing, failed create reporting the real reason, SES recipient warning, refusal without confirmation |

Run with `python -m pytest`: **60 tests** (content 16, build 10, contact Lambda 11, deploy 23), all passing. CI also runs `python -m portfolio check` and `cfn-lint`.

**Live checks after the first deployment:** all pages return 200; unknown paths show the 404 page; HTTP redirects to HTTPS; all security headers present; canonical URLs use the live address; the contact endpoint's CORS allows only the site's origin; a contact-form message delivered end to end.

**Manual checks done:** headless-Edge screenshots in dark and light themes, desktop (1440px) and mobile (390px), print-to-PDF of the resume (2 pages).

## 10. Configuration reference

| Setting | Where | Purpose |
|---|---|---|
| `site.url` | profile.yaml / injected at deploy | Base URL; the deploy step uses the stack's live `SiteUrl` |
| `site.contact_endpoint` | profile.yaml / injected at deploy | Enables the contact form |
| `CONTACT_TO`, `CONTACT_FROM` | Lambda environment (from stack parameters) | Email routing |
| `infra/params.yaml` | local, git-ignored | Stack parameters for deployment |
| `--port` | CLI | Dev server port (default 8000) |
