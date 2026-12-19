Day 3: Better Agents: Pydantic AI, Citations, and a Test Set

## Day 3: Better Agents and Evaluation Prep

Hello there,

Welcome to Day 3 of your free [7-day AI Agents Email Crash-Course](https://aishippinglabs.com/courses/aihero)!

Yesterday you built an agent by hand: every function call was connected manually. Today we make it easier to work with, and we prepare a repeatable way to check its answers.

## Your Today's Tasks

- Rebuild the agent with Pydantic AI: no JSON tool descriptions by hand, the library builds them from your function's docstring and type hints

- Add citations: the system prompt tells the agent to cite the filename of every source and turn it into a GitHub link
- Generate a labelled test set: sample 10 chunks from your data, ask an LLM for 3 questions each chunk answers, and store the chunk's filename next to each question
- Record agent runs: for each question, save the question, the tool calls, and the final answer to a JSONL file

[Open Day 3 in the course](https://aishippinglabs.com/courses/aihero/day-3/introduction){: .email-btn }

## Homework

- Add a docstring and type hints to your text_search function
- Initialize a Pydantic AI agent with your search tool and system prompt, and ask it the same questions you asked yesterday's version
- Generate a labelled test set: sample 10 documents, ask an LLM for questions each one answers, and store the document's filename next to each question
- Add citation instructions to the system prompt and check that the answers link to their source files
- Record at least 10 agent runs with the question, answer, and tool calls

Tomorrow we evaluate these recorded runs with an LLM judge and compare agent versions on the same questions.

If you have suggestions about the course content or would like to improve something, please let me know. Answer this email with your ideas!
