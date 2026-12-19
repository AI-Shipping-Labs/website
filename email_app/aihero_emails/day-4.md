Day 4: Offline Evaluation and Testing

## Day 4: Offline Evaluation and Testing

Hello there,

Welcome to Day 4 of your free [7-day AI Agents Email Crash-Course](https://aishippinglabs.com/courses/aihero)!

Yesterday we prepared the agent and recorded its first runs. But how good is this agent?

To answer this question, we evaluate it properly:

- Score the answers with an LLM judge: it checks whether the answer addresses the question and whether it cites the sources
- The judge writes its reasoning first, then gives a score: good or bad
- Run the labelled test set from yesterday through the agent and put questions, answers, and verdicts in one table
- Look at the failures: the search returned the wrong page, the agent answered around the question, or the judge was too strict

That's what we will learn about today. Every time you change something, you re-run the same evaluation, so you can tell whether the change helped.

[Open Day 4 in the course](https://aishippinglabs.com/courses/aihero/day-4/introduction){: .email-btn }

## Homework

- Run the labelled test set through your agent and collect the question, answer, and tool calls
- If your test set is small, extend it to around 100 questions before you start comparing versions
- Set up an LLM judge with two output fields, reasoning and score, and run it over your collected answers
- Try at least two different system prompts against the same test set and compare the results
- Change one thing at a time between runs, otherwise you won't know what caused the difference

Thanks for reading,

Alexey Grigorev
