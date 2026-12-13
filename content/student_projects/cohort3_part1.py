"""AI Engineering Buildcamp Cohort 3 showcase projects (part 1: Demo Day)."""
from .models import Fact, StudentProject

_DEMO_DAY_URL = 'https://youtu.be/kKUDZwdyuP4'

COHORT_3_PART_1 = (
    StudentProject(
        slug='quizgen',
        title='Quizgen',
        tagline=(
            'Generate tailored university exam questions directly from '
            'lecture slide PDFs, with professor review and grounding checks.'
        ),
        author='Salma Bouzid',
        problem=(
            'University professors spend hours writing fresh case-study, '
            'theory and applied-concept exam questions each term that stay '
            'strictly grounded in their own lecture slides.'
        ),
        built=(
            'A Next.js web app where professors upload a course PDF and pick '
            'the count and mix of case-study, theory and applied questions.',
            'An approval workflow to accept, edit or regenerate each '
            'question before exporting the final exam.',
            'Supabase logging of user actions, API cost, PDF size and '
            'regeneration prompts, paired with a grounding LLM judge.',
        ),
        how=(
            'Ingests uploaded lecture slide PDFs and takes professor '
            'constraints such as student context and question mix.',
            'Generates candidate exam questions with OpenAI models (after '
            'benchmarking against Claude).',
            'Runs an LLM judge verifying that every question is grounded in '
            'the uploaded slides and cannot be answered without them.',
            'Persists professor edits, approvals and cost metrics in '
            'Supabase.',
        ),
        stack=('Next.js', 'Supabase', 'OpenAI', 'LLM Judge'),
        facts=(
            Fact('3', 'question types: case, theory, applied'),
            Fact('Grounded', 'LLM judge checks slide dependency'),
            Fact('Tracked', 'cost and regeneration logs in Supabase'),
        ),
        standout=(
            'A founder-grade product with human-in-the-loop editing and an '
            'automated judge checking that questions truly require the course '
            'material.'
        ),
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'education', 'evaluation'),
        cohort='Cohort 3',
        source='AI Shipping Blog Cohort 3; Cohort 3 Demo Day',
    ),
    StudentProject(
        slug='ats-gap-analyser',
        title='ATS Gap Analyser',
        tagline=(
            'Compare your CV against any job description for a match score, '
            'missing keywords, grounded fixes and a tailored cover letter.'
        ),
        author='Amar Agrawal',
        problem=(
            'Job seekers apply to roles and hear nothing back without '
            'knowing whether their CV missed key ATS requirements or lacked '
            'the right framing.'
        ),
        built=(
            'A privacy-first Streamlit app accepting a CV and job URL or '
            'text, storing neither the CV nor the job description.',
            'A 0–100 match score, genuine missing-keyword list, grounded '
            'improvement advice and a downloadable .docx cover letter in '
            '7 languages.',
            'An evaluation loop across 50 hand-written cases that lifted '
            'recall from 60% in v1 to 88% in v6.',
        ),
        how=(
            'Runs a four-tool agent sequence: extract job requirements '
            '(with OR-condition awareness), score the CV, suggest '
            'improvements and draft a 3-paragraph cover letter.',
            'Retrieves improvement advice from 50 ATS best-practice '
            'documents indexed with minsearch.',
            'Keeps evaluation recall high on purpose so missing skills are '
            'flagged rather than silently missed.',
            'Runs live on Streamlit Cloud with zero persistence of user '
            'documents.',
        ),
        stack=('Python', 'OpenAI', 'minsearch', 'Streamlit', 'python-docx'),
        facts=(
            Fact('88%', 'recall across 50 manual eval cases'),
            Fact('50', 'ATS best-practice RAG documents'),
            Fact('Live', 'deployed on Streamlit Cloud'),
        ),
        standout=(
            'Iterative engineering backed by metrics: six evaluated '
            'versions, deliberate recall-precision tradeoff and strict '
            'no-storage privacy.'
        ),
        repo_url='https://github.com/Amar-Ag/ats-gap-analyser',
        demo_url='https://ats-gap-analyser.streamlit.app/',
        tags=('agents', 'rag', 'deployed'),
        cohort='Cohort 3',
        source=(
            'CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; '
            'GitHub README; Cohort 3 Demo Day'
        ),
    ),
    StudentProject(
        slug='chess-coach-agent',
        title='Chess Coach Agent',
        tagline=(
            'Import your Lichess or Chess.com games, spot costly habits '
            'with Stockfish and drill weak positions with spaced repetition.'
        ),
        author='Leo Cabibihan',
        problem=(
            'Club players play hundreds of online games without turning '
            'them into a training plan: chess engines flag centipawn loss '
            'but do not explain the human habit or reschedule missed tactics.'
        ),
        built=(
            'A FastAPI and React app that imports Chess.com, Lichess or PGN '
            'games (demoed on 2,700 games) and highlights critical moments.',
            'A Pydantic AI coach with 9 chess tools backed by Stockfish '
            'evaluations, BM25 lessons and pgvector.',
            'Stockfish-graded board drills with spaced repetition at 1, 3 '
            'and 7 days (doubling up to 30) and a /quality dashboard.',
        ),
        how=(
            'Scores moves with Stockfish and flags critical moments using '
            'winning-chance thresholds.',
            'Labels human patterns with theme detectors and pairs curated '
            'BM25 lessons with a 9-tool Pydantic AI coach.',
            'Turns mistakes into interactive drills that adapt difficulty '
            'per theme and still run via deterministic templates if no API '
            'key is set.',
            'Monitors runs with Logfire, tests offline in CI with '
            'TestModel and deploys live on Render.',
        ),
        stack=('FastAPI', 'React', 'PostgreSQL', 'pgvector', 'Pydantic AI',
               'Stockfish', 'BM25', 'Logfire', 'Render'),
        facts=(
            Fact('9', 'Stockfish-backed coach tools'),
            Fact('2,700', 'Lichess games imported in demo'),
            Fact('Live', 'deployed on Render'),
        ),
        standout=(
            'Every screen is grounded in the player’s own games and '
            'Stockfish evaluations, with offline CI tests and live Render '
            'deployment.'
        ),
        repo_url='https://github.com/leo-cabibihan/chess-coach-agent',
        demo_url='https://chess-coach-agent.onrender.com/',
        tags=('agents', 'deployed', 'evaluation'),
        cohort='Cohort 3',
        source=(
            'CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; '
            'GitHub README; Cohort 3 Demo Day'
        ),
    ),
    StudentProject(
        slug='document-preparation-agent',
        title='Document Preparation Agent',
        tagline=(
            'Classify mixed PDFs and enrich them with structured metadata '
            'manifests before they ever hit a RAG index.'
        ),
        author='Paulien Out & Alena Fojtik',
        problem=(
            'On-premise RAG pipelines fail when documents arrive in mixed '
            'folders with inconsistent metadata, preventing filters like '
            '"only the latest documents" or "only files by author X".'
        ),
        built=(
            'A CLI document-preparation pipeline that scans unsorted PDF '
            'folders and infers document class (arXiv, manual, EU doc or '
            'unknown).',
            'Deterministic extractors for file metadata, headers, footers, '
            'keywords and numbered chunks, with optional LLM enrichment.',
            'Structured JSON manifests ready for downstream RAG indexing '
            'plus pytest tests and ground-truth evaluation metrics.',
        ),
        how=(
            'Scans mixed PDF directories without relying on folder names.',
            'Extracts PDF properties and text heuristics locally, invoking '
            'OpenAI optionally for refined titles, summaries and keywords.',
            'Chunks text, computes optional local fallback embeddings and '
            'writes standardized JSON manifests.',
            'Evaluates classification and metadata quality against labeled '
            'ground-truth fixtures.',
        ),
        stack=('Python', 'OpenAI', 'PDF parsing', 'RAG', 'pytest', 'uv'),
        facts=(
            Fact('3', 'starter PDF classes: arXiv, manuals, EU'),
            Fact('JSON', 'standardized RAG-ready manifests'),
            Fact('Local', 'works with deterministic heuristics'),
        ),
        standout=(
            'Tackles the unglamorous data-prep bottleneck that makes or '
            'breaks enterprise on-premise RAG systems.'
        ),
        repo_url='https://github.com/PaulienOut/rag-dataprep-agent',
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'rag', 'data-prep'),
        cohort='Cohort 3',
        source=(
            'CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; '
            'GitHub README; Cohort 3 Demo Day'
        ),
    ),
    StudentProject(
        slug='research-radar',
        title='Research Radar',
        tagline=(
            'Daily arXiv paper digest ranked to your research profile that '
            'learns directly from star ratings clicked in your email.'
        ),
        author='Hana Ben Ali',
        problem=(
            'PhD researchers face 100 to 300 new arXiv papers every day in '
            'fast-moving categories, wasting hours scanning abstracts and '
            'still missing relevant work.'
        ),
        built=(
            'A daily multi-agent pipeline that fetches new arXiv papers, '
            'ranks them against a personal interest profile and emails the '
            'top 5 via Resend.',
            'A FastAPI feedback webhook that captures star clicks from the '
            'email and updates ground_truth_papers.csv automatically.',
            'A Streamlit dashboard tracking run timestamps, average scores '
            'and rating trends over time.',
        ),
        how=(
            'Stage 1 filters daily arXiv submissions via cosine similarity '
            'and an author boost to keep the top 15.',
            'Stage 2 re-ranks with an LLM ranker using a tuned 0.6 semantic '
            'and 0.4 LLM blend to select the top 5.',
            'Sends the HTML digest through Resend with embedded star-rating '
            'links wired to a FastAPI webhook.',
            'Writes ratings back into the ground-truth CSV, improving '
            'NDCG@5 from 0.871 to 0.923.',
        ),
        stack=('Python', 'FastAPI', 'Streamlit', 'Resend', 'arXiv API',
               'RAG', 'OpenAI'),
        facts=(
            Fact('0.923', 'NDCG@5 after blend tuning'),
            Fact('2-stage', 'semantic + LLM re-ranking'),
            Fact('Loop', 'in-email stars update ground truth'),
        ),
        standout=(
            'Closes the feedback loop cleanly: clicking a star in the '
            'morning email updates both the knowledge base and eval set.'
        ),
        repo_url='https://github.com/55382/Research_Radar_agent_phd_assistant',
        demo_url=_DEMO_DAY_URL,
        demo_label='Watch Demo Day',
        tags=('agents', 'rag', 'research'),
        cohort='Cohort 3',
        source=(
            'CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; '
            'GitHub README; Cohort 3 Demo Day'
        ),
    ),
)
