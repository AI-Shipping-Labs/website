Day 1: Welcome to Our 7-Day Email Course on Building AI Agents

Hello there,

Welcome to Day 1 of your free [7-day AI Agents Email Crash-Course](https://aishippinglabs.com/courses/aihero).

Over the next week, you'll learn how to build intelligent systems that can understand and interact with your data.

We'll create a conversational agent that can answer questions about any GitHub repository. Think of it as your personal AI assistant for documentation and code. If you're familiar with DeepWiki, it's similar, but tailored to your GitHub repository.

For that, we need to:

- Download and process data from the repo
- Put it inside a search engine
- Make the search engine available to our agent

In the first half of the course, we will focus on data preparation. Today we do the first two parts: downloading the data and splitting it into pieces small enough to search.

## Day 1: Ingest and Chunk Your Data

Today you set up your workspace: Python 3.10 or higher, uv for the project, and Jupyter for running the code step by step.

Then we download a GitHub repository with the gitsource library and read its markdown files (.md and .mdx). Many documentation files carry frontmatter: YAML metadata at the top of the file, with the title, tags and other fields. gitsource parses it for us, so each document keeps its metadata next to the text.

The running example in the lesson is the Evidently docs: 95 documents.

After that, we split the long documents into chunks. We use the sliding window: pieces of 2000 characters that move 1000 characters at a time, so neighbouring chunks overlap. Other approaches exist (token-based, sentence-based, LLM-based), and the lesson explains why we start with the simplest one.

Tomorrow we index these chunks and start searching them.

[Open Day 1 in the course](https://aishippinglabs.com/courses/aihero/day-1/introduction){: .email-btn }

## Homework

- Create a new uv project in the project directory
- Select a GitHub repo with documentation, preferably with .md files: you'll work with this repo all week
- Download and parse the markdown files with GithubRepositoryDataReader
- Look at what you got: how many documents, and do they have frontmatter?
- Chunk the documents with chunk_documents: try different size and step values (1000/500 vs 2000/1000)
- Inspect 10 to 15 chunks manually: are they self-contained?
- Pick the size and step that work best for your data and write down why
- Make a post on social media about what you're building

If you have any suggestions about the course content or want to improve something, let me know!

Thanks for reading,
Alexey Grigorev
