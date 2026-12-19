Title: Load testing with real traffic shapes
Date: 2026-12-23 10:00
Modified: 2026-12-23 18:30
Category: Travel
Tags: repair, travel
Authors: Ben Okafor
Slug: load-testing-with-real-traffic-shapes
Summary: Replaying production traffic found a lock contention bug at 900 rps.

Replaying production traffic found a lock contention bug at 900 rps. This post records what we did and what we would change.

## Background

Post 11 of the series. Notes were kept daily; every number below was measured, not estimated.

## What we did

1. Wrote down the starting state.
2. Changed one thing at a time.
    - Kept a log with timestamps.
    - Took photos before each step.
3. Compared the result with the starting state.

| Measure | Before | After |
|---|---|---|
| Time spent (hours) | 13 | 11 |
| Cost (euros) | 121 | 77 |

## Lessons

The main lesson from post 11: Replaying production traffic found a lock contention bug at 900 rps.
