# Method selection protocol

The host agent supplies semantic reasoning. Askovo supplies the professional method choice, execution capability and delivery-quality control. This reference defines the default method for each recurring product question, so a user who is not a researcher still gets a defensible research path.

## When to use this table

- The user states a product question in natural language.
- The host agent has not been told which research method to use.
- The question maps to one row below; use the default and record why.
- If no row fits, fall back to the method catalog (`assets/method-catalog.json`) and record the reasoning.

## Default methods by question

| User question | Default method | Professional judgment focus | Minimum evidence | Stop / escalate |
| --- | --- | --- | --- | --- |
| Is there an opportunity in this market? | Market and substitute research | Is there unmet demand, or only a crowded category? | Real user statements, substitutes, counterevidence | Escalate if no first-hand user material exists |
| Why don't users use my product? | Behavior data, feedback and churn analysis | Is it demand, experience or reach? | Observed behavior, funnel records, user quotes | Escalate if no product events exist |
| Users say they want this feature | Jobs-to-be-Done plus behavior validation | Does the stated request match real behavior? | Request records plus actual usage or spend | Never promote stated demand to validated demand |
| Which feature should we build first? | Opportunity comparison | User value, frequency and substitute cost | Comparable evidence per candidate | Escalate when candidates lack comparable evidence |
| Will users pay for this? | Price test and real-transaction validation | Gap between stated willingness and paid behavior | Price-sensitivity records, real payment if available | Payment proof is separate from intent |
| Should we keep investing in this direction? | Decision review over existing evidence | What changed since the last decision? | Counterevidence and new observations | Reopen the decision, do not silently rewrite it |

## Rules

1. **Select one default, name the alternative.** Record the chosen method and the runner-up, so a reviewer can see what was not done.
2. **Evidence type decides the claim.** Stated demand is E1; behavior is E2; acceptance is E3; payment is E4+/E5. A method never upgrades evidence by itself.
3. **Execution is part of the method.** A market study without real user material is a desk review; label it as such.
4. **Stop conditions are professional.** Each method carries a cost/time window; stop when the window closes or counterevidence is conclusive, and report what remains unknown.
5. **The host agent may override** the default with a stated reason; the override and reason are recorded in the loop log.

## Relationship to existing assets

- `assets/method-catalog.json` remains the full catalog; this table is the professional default layer over it.
- `references/product-reasoning.md` owns the seven-node spine; this table only chooses how to gather evidence for it.
- `references/collection-strategy.md` owns source and authorization rules; method choice never bypasses them.
