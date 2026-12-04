# High-Level Design: Personal Website

| | |
|---|---|
| **Project** | Personal portfolio website for Shailesh Dwivedi |
| **Author** | Shailesh Dhar Dwivedi |
| **Status** | **Live on AWS** at https://d3grzrpp7aqb1x.cloudfront.net · deployed with one command (`tools/deploy.py`) · custom domain to follow |
| **Related** | [Low-Level Design](LLD.md) · [README](../README.md) |

---

## 1. Purpose

A fast, secure and low-maintenance personal website that presents my career (19+ years in technology, currently Lead Site Reliability Engineer at Mastercard), my credentials and my AI/ML projects. It also serves as a working example of a Python-built, cloud-hosted, infrastructure-as-code system.

## 2. Goals and non-goals

**Goals**
- **One source of truth:** all content lives in a single YAML file. Updating the site means editing that file, not HTML.
- **Python-based:** the site generator, tests, tooling and the serverless backend are all Python.
- **Fast:** pre-rendered static pages served from a global CDN, with under 100 KB of CSS and JS and no frameworks.
- **Secure by default:** no servers to patch, a private storage bucket, HTTPS only, and a strict Content-Security-Policy.
- **Very low running cost:** under $1 a month (about $0.55) plus the domain.
- **Deployable to AWS** with infrastructure-as-code, so the environment can be reproduced from the repository.
- **Accessible and searchable:** semantic HTML, keyboard navigation, reduced-motion support and structured data.

**Non-goals**
- No CMS, database or user accounts. The content changes a few times a year, so a static site fits better.
- No server-side rendering at request time.
- No analytics or third-party trackers in version 1. This is a privacy choice, and it also keeps the CSP strict.

## 3. Requirements

### Functional

| ID | Requirement | Status |
|---|---|---|
| F1 | Home page: hero, stats, About, capabilities, experience timeline, featured projects, education | ✅ Built |
| F2 | Projects page with technology filters | ✅ Built |
| F3 | Credentials page: education, certifications, awards, languages | ✅ Built |
| F4 | Print-ready resume generated from the same data, exportable as a 2-page PDF | ✅ Built |
| F5 | Contact form that emails messages to the owner | ✅ Live on AWS, tested end to end |
| F6 | Command palette (Ctrl/⌘+K) for navigation | ✅ Built |
| F7 | Dark and light themes, following the OS preference | ✅ Built |
| F8 | Custom 404 page | ✅ Built |

### Non-functional

| Area | Target |
|---|---|
| Performance | Static HTML from a CDN edge; fingerprinted assets cached for 1 year; total page weight under 300 KB |
| Availability | Inherits S3 (designed for 99.99% availability) and CloudFront |
| Security | HTTPS only (TLS 1.2+), HSTS preload, strict CSP, no public bucket access, least-privilege IAM |
| Accessibility | WCAG 2.1 AA practices: skip link, focus styles, ARIA labelling, reduced motion, contrast |
| SEO | Canonical URLs, Open Graph cards, schema.org `Person` data, sitemap.xml, robots.txt |
| Maintainability | Automated tests, a link checker and CI on every push |
| Cost | Under $1 a month (about $0.55) plus the domain (see §9) |

## 4. Architecture overview

The system has two phases: a **build phase** that runs locally or in CI and turns content into a static site, and a **runtime phase** where AWS serves that site and handles contact messages.

```mermaid
flowchart LR
    subgraph Build["Build phase (local / CI)"]
        Y[content/profile.yaml] --> G[Python generator<br/>portfolio package]
        T[Jinja2 templates] --> G
        S[CSS / JS / images] --> G
        G --> D[dist/<br/>static site]
        G --> Q[Tests + link checker]
    end
    subgraph AWS["Runtime phase (AWS, us-east-1)"]
        S3[(S3 bucket<br/>private)]
        CF[CloudFront CDN<br/>+ edge function<br/>+ security headers]
        L[Lambda<br/>contact form<br/>Python 3.12]
        SES[Amazon SES]
    end
    D -- deploy: sync --> S3
    V((Visitor)) -- HTTPS --> CF
    CF -- origin access control --> S3
    V -- POST /contact JSON --> L
    L --> SES --> O((Owner's inbox))
```

## 5. Components

| Component | Technology | Responsibility |
|---|---|---|
| **Content** | YAML | All site data: profile, experience, education, projects, certifications |
| **Site generator** | Python 3.12, Jinja2, PyYAML | Validates content, works out dates and stats, renders pages, fingerprints assets, writes the sitemap |
| **Templates** | Jinja2 + HTML5 | Page layout and markup, with shared partials (icons, project cards) |
| **Front end** | CSS (custom properties), plain JavaScript | Themes, responsive layout, animations, command palette, filters, contact form |
| **Dev server** | Python `http.server` | Local preview with automatic rebuilds and production-style URLs |
| **Quality gates** | pytest, link checker, cfn-lint, GitHub Actions | 60 automated tests, broken-link detection, template linting, CI on every push |
| **Hosting** | Amazon S3 (private) | Stores the built site |
| **CDN** | Amazon CloudFront | Global HTTPS delivery, caching, HTTP/2 and HTTP/3, compression |
| **Edge logic** | CloudFront Functions (JS) | Pretty URLs, www → apex redirect |
| **Security headers** | CloudFront response headers policy | CSP, HSTS, X-Frame-Options, Referrer-Policy, Permissions-Policy |
| **Contact API** | AWS Lambda (Python) + Function URL | Validates and filters messages, sends email |
| **Email** | Amazon SES | Delivers contact messages to the owner |
| **DNS and TLS** | Route 53 + ACM | Domain records and a free, auto-renewing certificate |
| **Infrastructure-as-code** | AWS CloudFormation | Defines every AWS resource in `infra/template.yaml` |

## 6. Key data flows

### 6.1 Page view
1. The visitor requests `https://<domain>/projects/`.
2. CloudFront's viewer-request function rewrites the request to `/projects/index.html` and redirects `www` to the apex domain.
3. On a cache hit, the edge responds immediately. On a miss, CloudFront fetches the file from the private S3 bucket using Origin Access Control.
4. The response leaves with security headers attached.

### 6.2 Contact message
```mermaid
sequenceDiagram
    participant V as Visitor's browser
    participant L as Lambda (Function URL)
    participant S as Amazon SES
    participant O as Owner
    V->>V: Client-side validation
    V->>L: POST JSON {name, email, message, website}
    Note over L: CORS allows only the site's domain
    L->>L: Honeypot check, validation, header sanitising
    alt Bot (honeypot filled)
        L-->>V: 200 OK (silently dropped)
    else Invalid input
        L-->>V: 400 with reason
    else Valid
        L->>S: SendEmail (Reply-To = visitor)
        S->>O: Email
        L-->>V: 200 OK
    end
```

### 6.3 Publishing an update
Edit `profile.yaml` → `python -m portfolio check` (build + link check) → commit → CI runs the tests → `python tools/deploy.py --skip-infra`: build with the live URLs, sync only changed files to S3, then invalidate the CloudFront cache.

## 7. Key design decisions

| Decision | Chosen | Alternatives considered | Why |
|---|---|---|---|
| Site type | **Static, pre-rendered** | Flask/FastAPI server on App Runner or ECS | Content changes rarely. Static is faster, cheaper (~$1 vs ~$10–30 a month), has nothing to patch, and leaves almost nothing to attack |
| Generator | **Custom Python + Jinja2** (~600 lines, including comments) | Pelican, MkDocs, Hugo | Full control over a portfolio-specific data model and quality gates; written in Python as required |
| Content format | **One YAML file** | Markdown files, a headless CMS | Structured career data (dates, roles, metrics) fits YAML; easy to edit and review in git |
| Hosting | **S3 + CloudFront** | Amplify Hosting, GitHub Pages | Full control of headers and edge logic, everything in IaC, keeps the project on AWS |
| Bucket access | **Private bucket + Origin Access Control** | Public S3 website endpoint | Nothing reachable except through CloudFront and HTTPS |
| Contact API | **Lambda Function URL** | API Gateway, a third-party form service | Simplest serverless HTTPS endpoint with built-in CORS; no extra service or cost |
| Email | **SES** | SMTP relay, SNS | Native, cheap (cents per thousand), works in the SES sandbox for messages to yourself |
| IaC | **CloudFormation** | AWS CDK, Terraform | No extra toolchain (CDK needs Node.js, Terraform needs a state backend); one reviewable file |
| JavaScript | **Plain JS, no framework** | React, Alpine | About 10 KB with no dependencies, so nothing to update and nothing that slows the page |
| Cache strategy | **Content-hashed asset names** | Short TTLs with frequent invalidation | Assets cached for a year yet updates show instantly; HTML is always revalidated |

## 8. Security design

- **No servers:** there's no operating system or runtime to patch. Lambda's runtime is managed by AWS.
- **Private origin:** S3 Block Public Access is fully on. The bucket policy allows `s3:GetObject` only from this CloudFront distribution, checked against its `AWS:SourceArn`.
- **Transport:** HTTPS only (redirect), TLS 1.2+ (`TLSv1.2_2021`), HSTS for 2 years with `preload`.
- **Browser hardening:** CSP `script-src 'self'` with no inline scripts or styles anywhere. A test enforces this. `frame-ancestors 'none'` prevents clickjacking, and `object-src 'none'` and `base-uri 'self'` are also set.
- **Contact endpoint:**
  - CORS is limited to the site's domain.
  - Input length limits and email-format checks.
  - Line breaks are stripped from values used in email headers, so no headers can be injected.
  - A honeypot field catches bots.
  - Requests are capped at 20 KB.
  - IAM allows `ses:SendEmail` only from the configured sender address.
- **Privacy:** no cookies, no trackers. The owner's email isn't published on the site or in the public repository.
- **Secrets:** none in the repository. Deployment parameters (`infra/params.yaml`) are git-ignored.

## 9. Cost estimate (low-traffic personal site)

| Service | Expected usage | Approximate monthly cost |
|---|---|---|
| S3 | Under 5 MB stored, a few thousand requests | Under $0.05 |
| CloudFront | Well within the always-free tier (1 TB transfer, 10M requests) | $0.00 |
| CloudFront Functions | Within the free tier (2M invocations) | $0.00 |
| Lambda | A handful of contact messages (free tier: 1M requests) | $0.00 |
| SES | A handful of emails ($0.10 per 1,000) | Under $0.01 |
| Route 53 | 1 hosted zone | $0.50 |
| ACM certificate | Public certificate | Free |
| **Total** | | **About $0.55 a month**, plus the domain (about $13–15 a year for .com/.dev). Without a custom domain (the current `*.cloudfront.net` setup) there's no Route 53 charge: about $0.05 a month |

*Estimates are based on published AWS pricing. Check current prices before deploying.*

## 10. Availability and operations

- **Availability:** S3 and CloudFront are managed, multi-AZ and global, so there's no single server to fail. If the Lambda is down, the rest of the site still works and the form shows a friendly fallback.
- **Rollback:** S3 versioning keeps previous files for 30 days, and redeploying an earlier git commit restores any version.
- **Observability:** the Lambda logs to CloudWatch Logs (30-day retention). CloudFront has standard metrics. Planned: a CloudWatch alarm on Lambda errors and an uptime check.
- **Change safety:** the strict build refuses to deploy while placeholders remain (for example the default `example.com` domain). CI blocks merges that fail tests.

## 11. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Contact-form spam | Honeypot, validation, CORS. Next step: CAPTCHA or AWS WAF rate-limiting if spam appears |
| Lambda URL abuse running up cost | Lambda free tier covers 1M requests. Add AWS WAF or reserved concurrency if needed |
| SES sandbox limits | The sandbox only sends to verified addresses, so both the sender and the owner's inbox are verified (the deploy script warns if either isn't). Visitors are only the Reply-To, which needs no verification. Request production access only if needed |
| New AWS account restrictions | New accounts may need AWS Support to enable CloudFront. The deploy script reports the exact reason, and a failed first attempt cleans itself up |
| Certificate in the wrong region | The template requires an ARN in `us-east-1` (validated by parameter pattern) |
| Content mistakes (e.g. bad dates) | Schema validation and tests (date formats, end-before-start, required fields) |
| Domain expiry | Auto-renew at the registrar |

## 12. Roadmap

1. **Done:** Python deploy script (boto3) and the first deployment. The site is live at https://d3grzrpp7aqb1x.cloudfront.net.
2. **Next:** register the domain and request the ACM certificate, then redeploy to move the site onto it (Phase B in the [Deployment Guide](Deployment_Guide.pdf)).
3. **Then:** CI/CD deployment from GitHub Actions via OIDC (no stored AWS keys), with a CloudWatch alarm and uptime monitoring.
4. **Later:** a blog or writing section (Markdown), privacy-friendly analytics, and an optional AI "ask about my career" assistant.
