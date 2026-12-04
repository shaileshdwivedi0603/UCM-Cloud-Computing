# Personal Website: Python static site on AWS

[![CI](https://github.com/shaileshdwivedi0603/UCM-Cloud-Computing/actions/workflows/ci.yml/badge.svg)](https://github.com/shaileshdwivedi0603/UCM-Cloud-Computing/actions/workflows/ci.yml)

**Shailesh Dhar Dwivedi** · Lead Site Reliability Engineer, Mastercard · MS Data Science & AI, University of Central Missouri
[LinkedIn](https://www.linkedin.com/in/shailesh-dwivedi-22a24618) · [GitHub](https://github.com/shaileshdwivedi0603)

**Live site: https://d3grzrpp7aqb1x.cloudfront.net**

My personal portfolio website, built as a cloud-native project:
- A **Python static-site generator** turns one YAML file into a fast, accessible, SEO-ready website.
- It's served from **AWS**: S3 + CloudFront, with a serverless **Python Lambda** contact form, all defined as **infrastructure-as-code**.

| Document | What's inside |
|---|---|
| [High-Level Design](docs/HLD.md) | Goals, requirements, architecture, design decisions, security, cost, risks, roadmap |
| [Low-Level Design](docs/LLD.md) | Content schema, module APIs, build pipeline, front-end details, contact API contract, AWS resources, caching, testing |
| [System Design Document (Word)](docs/System_Design_Document.docx) | HLD and LLD combined into one formatted document with diagrams and a table of contents |
| [Deployment Guide (PDF)](docs/Deployment_Guide.pdf) · [Word](docs/Deployment_Guide.docx) | Step-by-step guide from a new AWS account to the live site, with troubleshooting |
| [Project demo deck](presentation/Portfolio_Website_Project_Demo.pptx) · [Speaker script](presentation/Demo_Script.docx) | 20-slide presentation with speaker notes, and the full spoken script |

---

## Status

| Part | Status |
|---|---|
| Site generator, 5 pages + 404, dark/light themes, command palette, print-ready resume | ✅ Done |
| Automated tests (60) + link checker + cfn-lint + GitHub Actions CI | ✅ Passing |
| Contact-form Lambda (Python) + SES | ✅ Live, tested end to end |
| AWS infrastructure (CloudFormation) | ✅ Deployed; works with or without a custom domain |
| One-command deploy script (`tools/deploy.py`) | ✅ Used for the live deployment; dry-run mode; tested against a simulated AWS |
| Live on AWS | ✅ https://d3grzrpp7aqb1x.cloudfront.net (HTTPS, security headers, contact form) |
| Custom domain | ⏳ Next step: Part 8 of the [Deployment Guide](docs/Deployment_Guide.pdf) |

## Features

- **One file to edit:** all content (profile, 12 roles, education, certifications, projects) lives in [`content/profile.yaml`](content/profile.yaml). Durations, the "19+ years" stats and the career timeline are calculated automatically.
- **Pages:** Home (hero, stats, about, capabilities, experience timeline, featured projects), Projects (filter by technology), Credentials, **Resume** (prints as a clean 2-page PDF), Contact, and a themed 404.
- **Touches of craft:**
  - an SRE-style "terminal" in the hero (`uptime` = career length)
  - a **Ctrl/⌘+K command palette**
  - animated stats
  - a dark/light theme that follows the OS preference
- **Fast:** no frameworks. About 39 KB of CSS + JS in total, and content-hashed asset names so browsers can cache them for a year.
- **Accessible:** semantic HTML, a skip link, keyboard navigation, ARIA labelling, and reduced-motion support. It also works without JavaScript.
- **SEO and sharing:** canonical URLs, Open Graph social card, schema.org `Person` structured data, sitemap.xml and robots.txt.
- **Secure by design:** a strict Content-Security-Policy (with a test making sure there are no inline scripts or styles), HSTS, a private S3 bucket behind CloudFront, least-privilege IAM, and a hardened contact endpoint (validation, honeypot, header-injection protection).

## Architecture

```mermaid
flowchart LR
    Y[profile.yaml] --> G[Python generator<br/>Jinja2]
    G --> D[dist/ static site]
    D -- deploy --> S3[(S3, private)]
    V((Visitor)) -- HTTPS --> CF[CloudFront<br/>+ security headers<br/>+ edge function]
    CF --> S3
    V -- contact form --> L[Lambda<br/>Python 3.12] --> SES[Amazon SES] --> I((Inbox))
```

| Layer | Technology |
|---|---|
| Generator | Python 3.12, Jinja2, PyYAML |
| Front end | HTML5, modern CSS (custom properties, grid, `clamp()`), plain JavaScript |
| Hosting / CDN | Amazon S3 + CloudFront (Origin Access Control, HTTP/3, CloudFront Functions) |
| Backend | AWS Lambda (arm64) + Function URL, Amazon SES |
| DNS / TLS | Route 53, AWS Certificate Manager |
| Infrastructure-as-code | AWS CloudFormation |
| Quality | pytest, custom link checker, GitHub Actions |

Estimated running cost: **about $0.55 a month** plus the domain (see [HLD §9](docs/HLD.md#9-cost-estimate-low-traffic-personal-site)).

## Run it locally

Requires Python 3.11+.

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

python -m portfolio serve          # http://localhost:8000, rebuilds when you save a file
```

| Command | Purpose |
|---|---|
| `python -m portfolio serve [--port N]` | Local preview with auto-rebuild |
| `python -m portfolio build` | Build the site into `dist/` |
| `python -m portfolio build --strict` | Build for production: fails if any placeholder (e.g. the `example.com` domain) remains |
| `python -m portfolio check` | Build and check every internal link and anchor |
| `python -m pytest` | Run the test suite |
| `python tools/make_og_card.py` | Regenerate the social-media preview image |

## Updating the content

1. Edit [`content/profile.yaml`](content/profile.yaml). Dates use `"YYYY-MM"`, and `"present"` marks a current role.
2. Preview with `python -m portfolio serve`.
3. Run `python -m portfolio check && python -m pytest`, then commit.

## Project structure

```
content/profile.yaml     all site content
portfolio/               Python generator (content, build, serve, linkcheck, CLI)
templates/               Jinja2 page templates
static/                  CSS, JavaScript, images
lambda/contact/app.py    contact-form Lambda
infra/template.yaml      CloudFormation (S3, CloudFront, Lambda, IAM, Route 53)
tools/deploy.py          one-command AWS deploy
tools/                   other helper scripts
tests/                   pytest suite
docs/                    HLD, LLD, design document, Deployment Guide
```

## Deployment

The step-by-step **[Deployment Guide](docs/Deployment_Guide.pdf)** ([Word version](docs/Deployment_Guide.docx)) goes from a new AWS account to a live site. In short:

```bash
copy infra\params.example.yaml infra\params.yaml   # then fill in your settings (git-ignored)
python tools/deploy.py --dry-run                    # preview; changes nothing
python tools/deploy.py                              # deploy the stack + site
python tools/deploy.py --skip-infra                 # later: fast content-only updates
```

- **Phase A (done):** with no domain configured, the site goes live on a free `https://xxxx.cloudfront.net` address. It's live at https://d3grzrpp7aqb1x.cloudfront.net.
- **Phase B:** add `domain_name`, `certificate_arn` and `hosted_zone_id` to the settings, then run the same command. The stack updates in place.

---

© Shailesh Dwivedi. Career details and content are personal and may not be reused.
