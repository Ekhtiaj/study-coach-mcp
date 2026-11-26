# Probability — Bayes' Theorem

## Definitions
- Prior P(H): belief before evidence
- Likelihood P(E|H): evidence given hypothesis
- Posterior P(H|E): updated belief after evidence
- Marginal P(E): total probability of evidence

## Bayes' Theorem
```
P(H|E) = P(E|H) · P(H) / P(E)
```
With law of total probability:
```
P(E) = Σ_i P(E|H_i) P(H_i)
```

## Worked Pattern (Medical Test)
Sensitivity = P(+|disease), Specificity = P(−|healthy)
False positive rate = 1 − specificity
Even accurate tests can yield low P(disease|+) when disease is rare (base-rate fallacy).

## Independence
Events A,B independent iff P(A∩B)=P(A)P(B) iff P(A|B)=P(A).

## Exam Checklist
- Identify prior vs likelihood
- Expand P(E) correctly
- Watch base-rate / rare-event traps
- Units: probabilities in [0,1]

## Pitfalls
Confusing P(E|H) with P(H|E); ignoring the prior; double-counting evidence.
