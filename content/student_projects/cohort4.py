"""AI Engineering Buildcamp Cohort 4 showcase projects."""
from .models import Fact, Screenshot, StudentProject

COHORT_4_PART_1 = (
    StudentProject(
        slug='ecofate',
        screenshot=Screenshot(1440, 840, 'Exposure risk cards, a facility map, and an assessment summary for benzene near Houston'),
        title='EcoFate',
        tagline=(
            'Ask about a chemical, a place or a facility and get a '
            'screening-level exposure risk profile with sources.'
        ),
        author='Jose Hernández',
        problem=(
            'Public health researchers, risk assessors and community '
            'advocates need to judge local chemical exposure quickly, but '
            'the data on industrial releases, chemical properties and '
            'environmental transport is spread across many separate '
            'databases.'
        ),
        built=(
            'A chat workspace where you name a chemical (by CAS number), a '
            'place or a facility and the agent decides what to look up.',
            'A screening-level risk profile: overview, facility map and a '
            'downloadable report, with the source of every value.',
            'An agent that stops and asks when a value it needs is missing '
            'instead of guessing.',
        ),
        how=(
            'A LangGraph agent chooses among 12 tools.',
            'Tools pull EPA TRI releases, chemical properties, toxicity '
            'benchmarks, stack parameters, weather and census population.',
            'Deterministic dispersion and exposure equations turn that '
            'data into the numbers; the LLM explains, it does not invent.',
            'Runs as a hosted app with accounts, saved keys, a daily limit, '
            'a background worker and Logfire monitoring.',
        ),
        stack=('LangGraph', 'OpenAI', 'PostgreSQL', 'Redis and Celery',
               'Docker Compose', 'Logfire', 'GitHub Actions'),
        facts=(
            Fact('12', 'agent tools'),
            Fact('50', 'hand-written evaluation questions'),
            Fact('Live', 'hosted at ecofate.org'),
        ),
        standout=(
            'The most complete shipped product in the cohort: a live '
            'service with auth, a worker, a load test and a citable DOI.'
        ),
        repo_url='https://github.com/jodhernandezbe/EcoFate',
        demo_url='https://ecofate.org',
        tags=('agents', 'tools', 'deployed'),
        cohort='Cohort 4',
        source='AISL Cohort 4 submission; GitHub README',
    ),
    StudentProject(
        slug='blues-lick-finder',
        screenshot=Screenshot(914, 980, 'Chat ranking three guitar lessons for Freddie King’s Hide Away'),
        title='Blues Lick Finder',
        tagline=(
            'An agent that finds well-taught blues guitar lessons and '
            'remembers what you chose to practice.'
        ),
        author='Vlad M',
        problem=(
            'Searching for a blues lesson means sifting through popular '
            'results to find one that actually teaches well, and nothing '
            'remembers which one you picked or what to practice next.'
        ),
        built=(
            'A chat agent: "best lesson for the Hide Away intro", "easy '
            'BB King licks, I am a beginner".',
            'Ranking on teaching quality: clear breakdown, slow '
            'demonstration, tab detail and the why behind the lick.',
            'A practice log to save, replay and like lessons, and ask what '
            'to practice today.',
        ),
        how=(
            'Searches embeddings over the transcripts of 750 lessons.',
            'The model picks among 7 tools and returns lesson ids with '
            'reasons.',
            'Code verifies every id against the lesson data and fills in '
            'title, channel, level and link, so the model cannot invent a '
            'lesson.',
            'Off-topic questions are declined without calling any tool.',
        ),
        stack=('Python', 'OpenAI', 'Embeddings', 'Streamlit', 'Logfire',
               'Docker', 'GitHub Actions'),
        facts=(
            Fact('750', 'lessons searched'),
            Fact('63/65', 'scenarios pass the tool-use check'),
            Fact('140', 'free unit tests'),
        ),
        standout=(
            'A small, charming idea executed with discipline: a 35-second '
            'demo video, verified outputs and honest limitations.'
        ),
        repo_url='https://github.com/MuddyWires/blues-lick-finder',
        tags=('agents', 'rag', 'evaluation'),
        cohort='Cohort 4',
        source='AISL Cohort 4 submission; GitHub README',
    ),
    StudentProject(
        slug='audio-angel',
        screenshot=Screenshot(1440, 925, 'Flagged words with review controls above a timestamped audio transcript'),
        title='Audio Angel',
        tagline=(
            'Tell your music player what you want to avoid and it edits the '
            'song around that choice.'
        ),
        author='Micah Johnson',
        problem=(
            'Content filters are binary: a song is explicit or it is not, '
            'one label for everyone. Audio Angel explores agentic '
            'accessibility: the listener defines their own boundaries and '
            'the software adapts the media, muting individual words '
            'instead of skipping whole tracks.'
        ),
        built=(
            'A Streamlit app: pick an Audius song or a podcast episode and '
            'write what you want muted.',
            'A muted MP3 where only the vocal stem is silenced and the '
            'beat plays on, next to the original for comparison.',
            'A feedback loop: thumbs up or down on flags and reports of '
            'misses turn into new ground truth.',
        ),
        how=(
            'Prepare, flag, review, render.',
            'Spleeter separates vocals on Modal and Deepgram produces a '
            'word-level transcript.',
            'A Pydantic AI agent with a 129-entry slang lexicon, hybrid '
            'retrieval and transcript search flags each line against the '
            'rules.',
            'ffmpeg mutes the flagged intervals and remixes the track.',
        ),
        stack=('Pydantic AI', 'Deepgram', 'Spleeter on Modal', 'ffmpeg',
               'Streamlit', 'Logfire', 'Docker Compose'),
        facts=(
            Fact('129', 'slang lexicon entries'),
            Fact('15', 'hand-labelled tracks'),
            Fact('0.88', 'lexicon retrieval hit@1'),
        ),
        standout=(
            'The most original problem framing: accessibility as '
            'per-listener rules, solved with audio engineering and an '
            'agent working together.'
        ),
        repo_url='https://github.com/micah-sircularity/audio-angel-capstone',
        tags=('agents', 'audio', 'accessibility'),
        cohort='Cohort 4',
        source='AISL Cohort 4 submission; GitHub README',
    ),
    StudentProject(
        slug='safe-change-agent',
        screenshot=Screenshot(1243, 980, 'Chat response tracing ClaimAccepted through the codebase with file and line references'),
        title='Safe Change Agent',
        tagline=(
            'Understand an unfamiliar AWS serverless codebase before you '
            'change it, with file and line citations.'
        ),
        author='Mahmoud Chebbani',
        problem=(
            'On a large serverless insurance system every spike in an '
            'unfamiliar area takes one to two days, rebuilding knowledge '
            'from old code, stale wiki pages and chat threads. Coding '
            'assistants read files but do not know the wiring, such as '
            'which EventBridge rule routes an event to which Lambda, and '
            'that lives in CDK.'
        ),
        built=(
            'A command line and remote agent that answers "who listens '
            'for ClaimAccepted?" with the rule, the handler and exact '
            'file:line references.',
            'An agent that rejects questions built on false premises and '
            'declines anything not about the repository.',
            'Cost reporting per question, so you see tool calls, tokens '
            'and dollars.',
        ),
        how=(
            'Four read-only tools: list files, search code, read a file '
            'and search docs. A missing path is an error, never an empty '
            'list.',
            'Built and tested on a public AWS serverless sample pinned to '
            'a commit.',
            'Runs locally on OpenAI or Bedrock and is deployed on Amazon '
            'Bedrock AgentCore Runtime with Claude Haiku 4.5.',
        ),
        stack=('Python', 'Amazon Bedrock AgentCore', 'Claude Haiku 4.5',
               'OpenAI', 'AWS CDK', 'Docker'),
        facts=(
            Fact('55', 'labelled evaluation scenarios'),
            Fact('4', 'read-only tools'),
            Fact('9', 'false-premise checks'),
        ),
        standout=(
            'Real day-job pain turned into a safe agent, with a strong '
            'honesty story: it says no when the question is wrong.'
        ),
        repo_url='https://github.com/mahmoudchebbani/safe-change-agent',
        tags=('agents', 'aws', 'evaluation'),
        cohort='Cohort 4',
        source='AISL Cohort 4 submission; GitHub README',
    ),
    StudentProject(
        slug='assay',
        screenshot=Screenshot(1440, 970, 'Evaluation screen with a take-home pay breakdown and tool validation metrics'),
        title='Assay',
        tagline=(
            'A financial planning assistant where every figure is checked '
            'against a deterministic calculator before you see it.'
        ),
        author='Abraham O. I.',
        problem=(
            'Language models are fluent and wrong with numbers, and tax '
            'and savings answers need exact figures. Assay currently '
            'answers questions for the United Kingdom and Nigeria and '
            'never supplies a tax rate that did not come from an official '
            'source.'
        ),
        built=(
            'A conversational assistant for take-home pay, pension '
            'contributions, salary versus dividends, ISA versus a general '
            'account, income tax and student loan repayment.',
            'A table of figures with every answer, so you can see how the '
            'number was reached.',
            'An agent that asks for missing facts instead of assuming.',
        ),
        how=(
            'Tax thresholds and rates live in versioned YAML rule packs, '
            'each value citing an official page.',
            'Deterministic calculators compute the money; the agent '
            'chooses tools and explains the result.',
            'A validator checks each displayed figure against a '
            'calculator result before the response is delivered.',
            'A provenance audit trail records where each value came from.',
        ),
        stack=('Python', 'Anthropic Claude', 'Pydantic', 'PostgreSQL',
               'Phoenix traces', 'YAML rule packs'),
        facts=(
            Fact('60', 'evaluation scenarios'),
            Fact('26', 'human-labelled responses'),
            Fact('370', 'tests'),
        ),
        standout=(
            'The clearest answer to a question every LLM builder gets '
            'asked: how do you make the numbers trustworthy?'
        ),
        repo_url='https://github.com/aybruhm/assay',
        tags=('agents', 'validation', 'finance'),
        cohort='Cohort 4',
        source='AISL Cohort 4 submission; GitHub README',
    ),
)
