# Method selection protocol

The host agent supplies semantic reasoning. Askovo supplies the professional method choice, execution capability and delivery-quality control. This reference defines the default method for each recurring product question, so a user who is not a researcher still gets a defensible research path — and gets the method their question needs, not a full business plan it does not.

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

## Narrow questions the seven-node chain over-serves

These are the questions users actually ask. Each one is a service, not a fragment of a business plan; answer it with the method named here and say that the seven-node chain was not run.

| User question | Default method | Deliverable that answers it | Do not |
| --- | --- | --- | --- |
| Why did activation/retention drop recently? | Funnel and cohort behavior analysis over product events | Diagnosis: which step, which segment, which substitute behavior changed | Do not rebuild the market study to explain an in-product drop |
| What did competitors just add? | Competitor and category change scan over public material | Change list with dates, sources and what it implies for our positioning | Do not turn a feature scan into a demand verdict |
| What are the three experience problems users most want fixed? | Complaint coding over support/community/comment corpora | Ranked problems with frequency, consequence and quotes | Do not rank by mention count alone |
| Is this pricing plan worth continuing to test? | Price test reading with explicit denominators | Continue/stop recommendation with the observed conversion and its limits | Do not read intent as payment |
| Which of these two audiences should we serve first? | Opportunity comparison across segments | Comparison on value, frequency, substitute cost and reach | Do not compare with non-comparable evidence |
| What should our coding agent build next from this research? | Validation-action projection | `askovo decide backlog` actions with acceptance and stop conditions | Do not claim the agent executed them |

## Rules

1. **Select one default, name the alternative.** Record the chosen method, the runner-up and the reason (including "no narrower method fit"), so a reviewer can see what was not done. Store the choice with the study, not only in the chat reply.
2. **Evidence type decides the claim.** Stated demand is E1; behavior is E2; acceptance is E3; payment is E4+/E5. A method never upgrades evidence by itself.
3. **Execution is part of the method.** A market study without real user material is a desk review; label it as such. A churn analysis without product events is a hypothesis generation pass, not a diagnosis.
4. **Stop conditions are professional.** Each method carries a cost/time window; stop when the window closes or counterevidence is conclusive, and report what remains unknown.
5. **One fallback before reporting failure.** When the first-choice route cannot run (no events, no accessible corpus, no eligible participant), name the alternative method that can run and what it loses; only if none fits, report the gap with the condition that would unblock it.
6. **The seven-node chain is a method, not the frame.** It is the default only for "what should we build, and is it worth building". Any other row above may stop at its own deliverable; extending into the chain later reuses the same evidence instead of restating it.
7. **The host agent may override** the default with a stated reason; the override and reason are recorded in the loop log. Submit the proposal to `askovo method-check --method <id> --reason "<why>" --have <input> --claim <type>` before running it: the command judges what can be judged mechanically (the id exists, the stage/domain fit, the reason is present, the evidence inputs and clearances the catalog requires are declared, the claims the catalog says the method cannot support). `semantic_fit` remains `HOST_JUDGED`; high-impact choices separately leave `independent_review=PENDING`. A structure check that passes is not a verdict that the method was the right choice. `--have` is only a declaration: `execution_readiness=READY` additionally requires each method to have a distinct, non-empty, method-bound `--material-ref METHOD_ID STUDY_DIR RECORD_ID` or `--execution-receipt METHOD_ID PATH`. These references verify existing imported/collected records, collection manifests, and survey/landing/prototype/diary runs read-only; they never rerun collection, write sources/evidence, or promote evidence. MCP `askovo_method_check` uses the same implementation.

## Relationship to existing assets

- `assets/method-catalog.json` remains the full catalog; this table is the professional default layer over it. `askovo method-check` reads the same catalog, so an override that names a method the catalog does not contain fails instead of silently degrading into a plausible-sounding report.
- `references/product-reasoning.md` owns the seven-node spine; this table chooses whether that spine, or a narrower method, answers the question.
- `references/collection-strategy.md` owns source and authorization rules; method choice never bypasses them.
