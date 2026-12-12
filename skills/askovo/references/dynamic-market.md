# Dynamic market structure protocol

Use this protocol when the question is about how a market changed over time, where an offer sits against competitors, or whether a market move produced a real result.

Do not use it for a single competitor lookup, a static feature comparison, or a brand introduction with no time dimension. A churn diagnosis, a pricing question or a feature-priority question can use its own method; state that the full dynamic-market workflow was not run.

## Trigger questions

- What changed in this market over the last 6–36 months?
- Which price band or capability band is still uncovered?
- Did a competitor's launch or price change take demand from someone else?
- Is the observed growth market expansion, new buyers, channel change, or switching?

## Workflow

1. **Frame the decision.** Write the decision, options (including not acting), owner, deadline and the cost of being wrong.
2. **Define the market scope.** Category, geography, target segment, job-to-be-done, time window, comparison unit, price basis, demand metric and the competitive set. Record what is excluded and why.
3. **Reconstruct the offer timeline.** For every offer, record `valid_from/valid_to`, price, feature profile and status. For every event, record `event_time` (when it happened) and `observation_time` (when it was learned), plus a source.
4. **Collect price observations.** Separate list price, transaction price, subscription price, usage price and total cost of ownership. Never use a competitor's list price as your own pricing evidence.
5. **Collect demand observations.** Record metric definition, denominator, period, geography and channel. Wholesale, delivery, retail, insurance registration, revenue and paid users are different metrics.
6. **Collect customer choice evidence.** Record the considered set, chosen offer, rejected offers, decision factors, switching source, sample size, population and recruitment. A convenience sample is not a market estimate.
7. **Validate and derive.** Run `askovo market validate` and `askovo market derive`. Fix structural errors before rendering.
8. **Render and write back.** Run `askovo market render`. Put the findings that matter into `business.competitive_alternatives`, `business.positioning`, `business.pricing_hypothesis`, `business.market_estimates` or `business.dynamic_market`. Do not create a second market truth.

## Commands

```bash
askovo market init STUDY
askovo market validate STUDY
askovo market derive STUDY
askovo market render STUDY
askovo market status STUDY
```

## Evidence rules

- Observations need `sources[]`; numbers without a source stay out of the artifact.
- `claims[].kind` separates `observed`, `derived`, `inferred` and `unknown`.
- `claims[].causal_level` separates `temporal_association`, `mechanism_supported` and `causally_identified`. Do not upgrade a temporal association to a causal claim.
- A price-band gap is `relative_white_space` unless the competitive set is close to the whole market.
- A share requires a market total or denominator. Without one, report absolute volume only.
- A direct competitive relation needs customer-choice evidence, not just price overlap.
- The artifact cannot validate the business node by itself; `E4+` or `E5` own commercial evidence is still required.

## Stop conditions

Stop and report a gap when:

- the market boundary or comparison unit is undefined;
- price or demand metrics are mixed without an override reason;
- the only demand evidence is a single point or a peak month;
- a direct relation has no customer-choice evidence;
- a causal claim has no mechanism or identification design;
- the artifact has no link to a decision chain.
