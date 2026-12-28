<p align="center">
  <img src="https://raw.githubusercontent.com/roy-tong/Askovo/main/assets/brand/askovo-logo-600.png" alt="Askovo" width="300">
</p>

<p align="center"><b>English</b> | <a href="README.zh-CN.md">简体中文</a></p>

# Askovo

> [!IMPORTANT]
> **Consolidation Notice (2026-12):** Askovo's primary user/market research, seven-node buyer-pain reasoning chain, demand validation, and IPD portfolio capabilities have been consolidated into **[Resovo (`roy-tong/Resovo`)](https://github.com/roy-tong/Resovo)** ([Product Page](https://roy-tong.github.io/ovo/resovo/en.html)) as its Market Research Mode. Existing `askovo` CLI commands remain supported via compatibility aliases; please start new projects in **[Resovo](https://github.com/roy-tong/Resovo)**.

**Build what people actually need.**

Open-source AI-native empirical research and demand validation. Organize real user research, test demand assumptions, and return evidence, counterevidence and a reviewable product decision.

*Scope: empirical research and demand validation, not generic report generation.*

Askovo is the empirical research and demand-validation engine inside **[OVO Lab](https://roy-tong.github.io/ovo/en.html)** (*Deliver Outcomes, Not Software Seats*). Bring a product idea, an assumption or a live product: Askovo finds real user and market evidence, outputs hash-pinned `product-reasoning.json` pain nodes for downstream growth/ad engines (Growovo, Folovo, Adovo), and revisits the decision whenever new evidence arrives.

[OVO Lab unified website](https://roy-tong.github.io/ovo/) · [Decision replay](https://roy-tong.github.io/Askovo/en/examples/decision-replay.html) · [Quickstart](docs/quickstart.md) · [Current capabilities](docs/feature-status.md)

**Follow the build:** [X @elliwoodtong](https://x.com/elliwoodtong) · [Join the OVO Lab Discord](https://discord.gg/UqrM8MCXb)

[![CI](https://github.com/roy-tong/Askovo/actions/workflows/tests.yml/badge.svg)](https://github.com/roy-tong/Askovo/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/askovo)](https://pypi.org/project/askovo/)
[![License](https://img.shields.io/badge/License-MIT-blue)](LICENSE)

## Why we exist

AI is expanding what one person is responsible for faster than it is expanding their expertise. A product manager can now ship software; an engineer can now start a company. But using AI is not the same as knowing how to research a market, judge a sample or validate a demand.

The result is an **expertise gap**: people are asked to make professional product decisions without the professional research capability those decisions require. Askovo exists to close that gap — by turning market research, user research and demand validation into a service anyone can delegate.

## The problem: a general agent can design the study. Askovo brings back the evidence.

A plausible answer is cheap when the model already has enough context. The expensive part is finding the user who disagrees, the substitute people already rely on, the behavior that contradicts the pitch, and the result that should change the roadmap.

Research design and judgment are increasingly covered by general LLMs. Real research execution, data acquisition and demand validation are not. That is where Askovo concentrates.

## What you get

- **Discover the Demand.** Find real user needs instead of summarizing what is already known.
- **Understand the Market.** Map users, competitors, substitutes and unmet demand — and reconstruct how offers, prices and demand moved over time.
- **Validate the Hypothesis.** Reduce product uncertainty through actual research and experiments.
- **Improve the Decision.** Turn research into product scope, trade-offs and resource choices.
- **Plan the Portfolio.** Compare products, charters, shared capabilities and a 12-month roadmap.

### Three research services

| Service | Start with | Business delivery |
| --- | --- | --- |
| **Opportunity Research** | An industry, technology or product idea | Real user problems, existing substitutes, counterevidence and an evidence-backed opportunity |
| **Demand Validation** | A demand assumption or product concept | Participant screening, local experiment contracts, concept/prototype observations and a clear validation result |
| **Product Intelligence** | A live product | Durable research watches, incremental evidence and a changing picture of users, competitors and demand |

The first service creates the magic moment: **“I found something important that I did not know.”** The second helps a real decision. The third keeps the decision current.

## Real example: 109,429 comments changed the build order

One real research project analyzed **109,429 deduplicated comments across 8 communities over 24 months**. It moved the product sequence from dedicated hardware to software and export validation first. That is a convenience sample, not a user count or a market-share estimate.

A good first result changes what the team does next: find the unknown, test the assumption, change or reaffirm a decision, and review it again when new evidence arrives. [Inspect the research method](docs/product-reasoning.md) · [See how a counterexample changes a decision](https://roy-tong.github.io/Askovo/en/examples/decision-replay.html).

## How it works

Your host agent decides the research path. Askovo supplies the capabilities and the rules that protect research quality:

1. **Frame a consequential decision.** Start with a real choice, not a generic research prompt.
2. **Acquire what is missing.** Collect public material or import authorized customer feedback, interviews and product records.
3. **Challenge the answer.** Keep exact source material, alternative explanations and coverage gaps attached to each candidate.
4. **Validate when evidence is insufficient.** Use participant screening and local experiment runtimes where appropriate; public recruitment and deployment require separately authorized services.
5. **Deliver and revisit.** Produce a Decision Brief, record the owner’s choice and reopen it when new evidence arrives.

## Start in two ways

### For agent users

Bring the research question to your agent — no task file or study config:

> I want to build an AI billing product for indie developers. Research real user demand, competitors and substitutes, validate which needs are worth building, and give me a first product recommendation.

The host agent restates the decision, success criteria and authorization boundary, then starts the research engine (`askovo do` is the underlying no-config entry).

### For developers

Run the offline sample first:

<!--OVO:askovo-stable-->
```bash
pipx install askovo==2.41.2
askovo demo
```
<!--/OVO:askovo-stable-->

Or start a dry-run research question directly:

```bash
askovo do "Should we rebuild onboarding for small teams?" --domain software --dry-run
```

For a whole decision task:

```bash
askovo decide start --input task.json
askovo decide status TASK_ID
askovo decide brief TASK_ID --format md
askovo decide backlog TASK_ID --format md
askovo decide review TASK_ID --by "$USER"
```

In an interactive terminal, `decide status` leads with the business result, open items and next step. Use `--format json` for the complete task and audit state; non-interactive output remains JSON.

## Integrations

CLI, Agent Skill and MCP share the same research engine. Use the high-level `decide` entry, or compose collection, analysis, experiments and evidence exports as atomic capabilities.

- [CLI reference](docs/cli.md)
- [Agent Skill](skills/askovo/SKILL.md)
- [Platforms and connectors](docs/connectors.md)

## Quality and trust

- External collection runs on source authorization; a source that cannot be accessed stays as a named gap while the rest of the study continues.
- Delivered results separate what was observed, what was inferred and what remains unknown; simulated users stay out of demand evidence.
- `decide review` is a deterministic system quality gate that reports pass, needs_work or fail and names the next fix; independent human review and evidence promotion remain separate decisions.
- Local experiments deliver scoped observations; recruitment, public deployment and product acceptance each carry their own receipt and can be completed in later rounds.

## Research and philosophy

Askovo stands on decades of research and product-decision practice, not on a better prompt:

| Tradition | What it contributes |
| --- | --- |
| Nielsen / Ipsos / Kantar | Sampling, representativeness, demand reality |
| Jobs to be Done | The work users are actually trying to get done |
| Digital analytics | Observed behavior over stated preference |
| Lean Startup / A/B testing | Cheap, real tests of product assumptions |
| Product discovery | Turning research into product decisions |
| Deep Research | Automating the heavy information work |

The long-term goal is an **autonomous empirical research and demand validation service** — closer to an AI-native research team than to an AI research assistant.

## Roadmap

- **Available now:** research collection and imports, evidence provenance, counterexample review, Decision Briefs, participant screening, local survey/landing/prototype/diary runtimes, research watches and proof exports.
- **Being validated next:** real participant recruitment, public experiment hosting, richer product-event sources and continuous host-led research.
- **Still to prove with users:** independent first-task success, a second decision review by the same owner and repeated external adoption.

See [feature status](docs/feature-status.md) for the implementation boundary.

## OVO ecosystem

OVO Lab is AI-native professional services. We choose work that benefits from stronger models and general agents, yet still needs professional assets, operations and accountability.

- **Verovo** — AI economics and financial verification: audit AI spend back to actual tasks.
- **Growovo** — revenue growth and sales development: deliver qualified opportunities, not send volume.
- **Askovo** — empirical research and demand validation: validate product decisions with primary evidence.
- **Folovo** — professional information and content operations (early preview): turn sustained information advantage into content.

## Continue

- [Quickstart](docs/quickstart.md)
- [Demand-validation guide](https://roy-tong.github.io/Askovo/guides/need-validation.html)
- [Product and business reasoning](docs/product-reasoning.md)
- [Decision Brief](docs/decision-brief.md)
- [Platforms and connectors](docs/connectors.md)
- [CLI reference](docs/cli.md)
- [Agent Skill](skills/askovo/SKILL.md) · [llms.txt](llms.txt) · [AGENTS.md](AGENTS.md)

Askovo is MIT open source. Bring one consequential product decision through the [task page](https://roy-tong.github.io/Askovo/first-look.html), or open a reproducible issue on [GitHub](https://github.com/roy-tong/Askovo/issues).
