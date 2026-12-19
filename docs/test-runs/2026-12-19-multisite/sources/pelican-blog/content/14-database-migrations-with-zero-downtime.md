Title: Database migrations with zero downtime
Date: 2026-03-02 10:00
Modified: 2026-03-02 18:30
Category: Travel
Tags: journey, travel
Authors: Asha Rao
Slug: database-migrations-with-zero-downtime
Summary: Expand-and-contract migrations took three deploys per schema change.

Expand-and-contract migrations took three deploys per schema change. This post records what we did and what we would change.

## Background

Post 14 of the series. Notes were kept daily; every number below was measured, not estimated.

## What we did

1. Wrote down the starting state.
2. Changed one thing at a time.
    - Kept a log with timestamps.
    - Took photos before each step.
3. Compared the result with the starting state.

| Measure | Before | After |
|---|---|---|
| Time spent (hours) | 16 | 14 |
| Cost (euros) | 154 | 98 |

## Lessons

The main lesson from post 14: Expand-and-contract migrations took three deploys per schema change.
