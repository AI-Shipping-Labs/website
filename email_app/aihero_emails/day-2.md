Day 2: Text Search and Your First Agent

## Day 2: Search and Your First Agent

Welcome to Day 2 of our [7-Day AI Agents Crash-Course](https://aishippinglabs.com/courses/aihero).

Yesterday, we downloaded the data from a GitHub repository and chunked the long pages into pieces we can work with.

Today we put those chunks into a search engine, so we can find the relevant ones for any question. Then we hand that search engine to an LLM and let it decide when to use it.

## Your today's tasks

- Index the chunks with minsearch, a small in-memory text search library
- Wrap the index in a text_search function
- Describe the function as a tool and build your first agent with OpenAI function calling
- Write the system prompt that tells the agent how to use the search

One thing to note: we only build text search in this course. The lesson also explains vector search and hybrid search, and why we don't start with them: text search is faster, easier to debug, and works well for many use cases. We add complexity only when text search isn't sufficient.

By the end of the day, you'll have an agent that answers questions about your own repository.

[Open Day 2 in the course](https://aishippinglabs.com/courses/aihero/day-2/introduction){: .email-btn }

## Homework

- Index the chunks from your project with minsearch, with the right text_fields for your data
- Come up with 5 to 10 test questions a user might ask about your data
- Run text search for each question: do the top 5 results make sense?
- Wrap your index in a text_search function
- Write a system prompt that names your repo and describes what data the agent can access
- Describe text_search in the tool format the OpenAI API expects and run the function calling loop
- Ask the agent 5 to 10 questions: does it use the tool, and are the answers grounded in your data?
- Add citation instructions to the system prompt, so the agent references the source files in its answers

## Coming up tomorrow (Day 3)

Tomorrow we rebuild this agent with Pydantic AI, add citations, and prepare it for evaluation: a labelled test set and recorded runs.
