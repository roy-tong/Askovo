# Product portfolio protocol

Use this protocol when the question spans multiple products or business lines: which market to enter, which product to fund first, which capabilities are shared, or what each product should become in the next 12 months.

Do not use it for a single product's feature priority, a static competitor table, or an early idea with no portfolio. A single-product question gets the seven-node chain, dynamic market, or its own narrower method.

## Trigger questions

- Which product should lead the portfolio?
- Which markets are shared, adjacent, or independent?
- Which capabilities should be shared, and which must stay product-specific?
- What is each product's charter, boundary, and 12-month roadmap?
- Which product should be held, shrunk, merged, or stopped?

## Workflow

1. **Frame the portfolio decision.** Name the decision, options (including holding or stopping), owner, deadline and cost of being wrong.
2. **Define markets.** For each market: definition, buyer roles, buying process, competition, and evidence status. Do not use a total market report as the product's market.
3. **Write product charters.** For each product: stage, market, target segment, problem, value proposition, product boundary, non-goals, business model, investment hypothesis, evidence and status.
4. **Capture customer requirements.** Segment, job-to-be-done, pain, need, priority and evidence status. A requirement without evidence stays `hypothesis`.
5. **Map capabilities.** Name each capability, which products use it, whether it is shared, maturity and dependency. A shared capability without evidence is a hypothesis, not leverage.
6. **Build the roadmap.** Use 0–3, 3–6, 6–12 and 12m+ horizons. Every item needs a success metric, investment level, dependency and status.
7. **Record decisions.** Decision, options, recommendation, rationale, owner, date, status and evidence. A decision without evidence is a preference.
8. **Validate and render.** Run `askovo portfolio validate`, `derive`, `render` and `status`. Write the findings back into the relevant product chains or family research; do not create a second product truth.

## Commands

```bash
askovo portfolio init STUDY
askovo portfolio validate STUDY
askovo portfolio derive STUDY
askovo portfolio render STUDY
askovo portfolio status STUDY
```

## Evidence rules

- `sources[]` is the traceability root; every product, market, requirement, capability, roadmap item and decision cites `evidence_refs`.
- A product charter is incomplete when target segment, problem, value, boundary, business model or investment hypothesis is missing.
- A shared capability must name at least two products and its dependency.
- A roadmap item without a success metric is not prioritizable.
- A decision without options, rationale, owner, date or evidence is not a decision record.
- `claims[].kind` separates `observed`, `derived`, `inferred` and `unknown`; `causal_level` separates temporal association, mechanism support and causal identification.
- A portfolio study does not estimate market size. Use `market_estimates` with population, time window, unit, formula and source.

## Stop conditions

Stop and report a gap when:

- the portfolio has fewer than two products;
- a product has no market or no customer requirement;
- a market is not served by any product;
- a shared capability has no evidence or no owner;
- a roadmap item has no success metric;
- a decision has no evidence or no owner;
- the portfolio is not linked to a decision chain or product repository.
