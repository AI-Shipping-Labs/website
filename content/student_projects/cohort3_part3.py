"""AI Engineering Buildcamp Cohort 3 showcase projects (part 3)."""
from .models import Fact, StudentProject

COHORT_3_PART_3 = (
    StudentProject(
        slug='workerchronicle',
        title='WorkerChronicle',
        tagline=(
            'Turn your career history into a verified claim-and-evidence '
            'library for grounded cover letters and interview prep.'
        ),
        author='Miki Foster',
        problem=(
            'Engineers forget the pivotal details of past projects over '
            'time, and generic LLMs flatten cover letters by inventing '
            'polished fluff instead of citing real work.'
        ),
        built=(
            'A claim-evidence library (CLI + Streamlit) that extracts '
            'atomic ownership claims and verbatim supporting facts from '
            'your resume and raw notes.',
            'Argument-driven outline and cover-letter generation that maps '
            'your verified claims directly to a job description.',
            'A personal gold-standard calibration set validating the claim '
            'judge before every extraction run.',
        ),
        how=(
            'Ingests your paragraph library and extracts atomic claims, '
            'supporting evidence items and synthesized conclusions.',
            'Validates each claim with a judge that rejects vague '
            'capability statements lacking concrete evidence.',
            'Calibrates the judge against at least 5 approved and 5 '
            'rejected gold-standard examples to catch prompt drift.',
            'Scores claims against a target job description to produce an '
            'editable outline, grounded cover letter and interview prompts.',
        ),
        stack=('Python', 'Anthropic Claude', 'Streamlit', 'CLI', 'uv'),
        facts=(
            Fact('3-tier', 'claims, evidence and conclusions'),
            Fact('Calibrated', 'personal gold-standard judge set'),
            Fact('Grounded', 'zero invented resume claims'),
        ),
        standout=(
            'Treats career writing as an evidence-verification problem, '
            'with a personal calibration baseline that guards against drift.'
        ),
        repo_url='https://github.com/MikiYamFos/work-chronicle',
        tags=('agents', 'evaluation', 'productivity'),
        cohort='Cohort 3',
        source='CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; GitHub README',
    ),
    StudentProject(
        slug='multi-agent-software-development-platform',
        title='Multi-Agent Software Development Platform',
        tagline=(
            'Convert a plain-English requirement into user stories, '
            'architecture, backend code, tests, review and a draft GitHub PR.'
        ),
        author='Nitesh Mishra',
        problem=(
            'Moving a feature from requirement to tested, reviewed code '
            'requires coordination across PM, architecture, development, QA '
            'and review steps that slow down solo developers and small teams.'
        ),
        built=(
            'A six-agent delivery pipeline covering PM, Architect, '
            'Developer, QA, Code Review and AutoFix roles.',
            'A mandatory human confirmation gate between user-story '
            'planning and code generation.',
            'Optional JIRA epic creation, draft GitHub pull requests and '
            'downloadable ZIP artifact bundles.',
        ),
        how=(
            'PM agent writes structured user stories and acceptance '
            'criteria, pausing for human approval before code generation.',
            'Architect agent produces the system design and Mermaid diagram.',
            'Developer and Review agents use RAG over a best-practices '
            'knowledge base while QA generates tests and AutoFix applies '
            'accepted comments.',
            'Packages code, tests, architecture and README into a ZIP file '
            'or opens a draft GitHub PR.',
        ),
        stack=('Python', 'Multi-agent orchestration', 'RAG', 'Mermaid',
               'GitHub API', 'JIRA API'),
        facts=(
            Fact('6', 'specialist software delivery agents'),
            Fact('HITL', 'human gate before code generation'),
            Fact('End-to-end', 'stories to tests and draft PR'),
        ),
        standout=(
            'Combines RAG-backed coding and review standards with an '
            'explicit human approval gate before writing code.'
        ),
        repo_url=(
            'https://github.com/mishranitesh/'
            'AI_Engineering_Buildcamp_From_RAG_to_Agents/tree/main/'
            'capstone/multi-agent-dev-platform'
        ),
        tags=('agents', 'multi-agent', 'devtools'),
        cohort='Cohort 3',
        source='CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; GitHub README',
    ),
    StudentProject(
        slug='learnmate-ai',
        title='LearnMate AI',
        tagline=(
            'Turn any YouTube tutorial into a concept map and spaced-'
            'repetition active-recall sessions built to run on cheap models.'
        ),
        author='Dianne Bronola',
        problem=(
            'Learners watch coding tutorials, feel they understand them and '
            'forget most of it a week later, while rewatching full videos '
            'is slow and passive.'
        ),
        built=(
            'A FastAPI and React companion that ingests a YouTube URL into '
            'a deduplicated concept knowledge map.',
            'Conversational review sessions that quiz concepts, give hints, '
            'generate coding exercises and track mastery decay.',
            'A disciplined two-zone design engineered to stay reliable on '
            'gpt-4o-mini.',
        ),
        how=(
            'Zone 1 runs a deterministic code-orchestrated pipeline: fetch '
            'transcript, detect lesson type, chunk, extract concepts and '
            'save to SQLite and ChromaDB.',
            'Zone 2 uses a Pydantic AI review agent solely for the '
            'open-ended concept conversation while Python owns scheduling '
            'and mastery math.',
            'Isolated LLM judges grade text answers and code exercises '
            'without sharing the tutoring conversation history.',
            'Supports post-watch review, free review and returning to '
            'fading concepts.',
        ),
        stack=('FastAPI', 'React', 'Pydantic AI', 'OpenAI', 'SQLite',
               'ChromaDB'),
        facts=(
            Fact('2-zone', 'code pipeline + focused review agent'),
            Fact('Isolated', 'separate answer and code judges'),
            Fact('gpt-4o-mini', 'engineered for low-cost reliability'),
        ),
        standout=(
            'Crystal-clear boundary between deterministic code and agent '
            'autonomy, proving cheap models excel with tight architecture.'
        ),
        repo_url='https://github.com/dinobronx/learnmate-ai',
        tags=('agents', 'education', 'evaluation'),
        cohort='Cohort 3',
        source='CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; GitHub README',
    ),
    StudentProject(
        slug='gapfinder',
        title='GapFinder',
        tagline=(
            'Quiz yourself on any YouTube tutorial to pinpoint what you '
            'understood, what you missed and which timestamps to rewatch.'
        ),
        author='Katja Weber',
        problem=(
            'Long educational YouTube videos make it hard to tell which '
            'concepts actually stuck and which parts of the video are worth '
            'revisiting.'
        ),
        built=(
            'A Streamlit study assistant that fetches a YouTube transcript, '
            'indexes chunks in minsearch and generates diagnostic questions.',
            'Three question styles progressing from concept coverage to '
            'explain-in-your-own-words and transfer prompts.',
            'A structured gap report separating mastered concepts, missed '
            'ideas and exact video sections to rewatch.',
        ),
        how=(
            'Extracts the YouTube video id, downloads the transcript and '
            'builds a lightweight local minsearch retrieval index.',
            'Uses a Pydantic AI agent to generate tailored diagnostic '
            'questions grounded in the transcript.',
            'Evaluates learner responses against the video’s key concepts '
            'to surface gaps and misunderstandings.',
            'Traces sessions in Logfire and outputs targeted timestamps to '
            'review.',
        ),
        stack=('Pydantic AI', 'OpenAI', 'Streamlit', 'minsearch', 'Logfire'),
        facts=(
            Fact('3', 'diagnostic question levels'),
            Fact('Targeted', 'exact video sections to rewatch'),
            Fact('Traced', 'Logfire session monitoring'),
        ),
        standout=(
            'Turns passive video watching into a fast diagnostic check '
            'that tells you the exact minutes worth rewatching.'
        ),
        repo_url='https://github.com/katjaweb/gapfinder',
        tags=('agents', 'rag', 'education'),
        cohort='Cohort 3',
        source='CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; GitHub README',
    ),
)
