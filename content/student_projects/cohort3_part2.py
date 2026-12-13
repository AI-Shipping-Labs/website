"""AI Engineering Buildcamp Cohort 3 showcase projects (part 2)."""
from .models import Fact, StudentProject

COHORT_3_PART_2 = (
    StudentProject(
        slug='ai-diet-coach',
        title='AI Diet Coach',
        tagline=(
            'A personalized weekly meal planner and diet coach built for '
            'Southeast Asian cuisines, nutrition tracking and restaurant swaps.'
        ),
        author='Thet Su Win',
        problem=(
            'Most Western diet apps ignore Southeast Asian dishes and '
            'real-life schedules, leaving users with generic calorie '
            'counters instead of an adaptable personal coach.'
        ),
        built=(
            'A live Streamlit app that learns user goals, dietary '
            'restrictions, cuisines and location to build 7-day meal plans.',
            'A 256-recipe database combining 201 TheMealDB dishes with 55 '
            'curated Asian recipes, plus USDA nutrition and Google Maps '
            'restaurant lookup.',
            'Meal swapping, weight tracking, shopping lists, Logfire '
            'monitoring and a 4-version LLM judge evaluation.',
        ),
        how=(
            'Onboards the user with goals, cuisine preferences and location '
            'before generating a structured 7-day meal plan.',
            'Searches the 256-recipe corpus, checks USDA nutrition data and '
            'suggests nearby restaurants via Google Maps when plans change.',
            'Tracks daily meals and weight progress with an integrated '
            'monitoring dashboard and Logfire traces.',
            'Iterated an LLM judge across 4 versions on 88 labeled answers, '
            'raising accuracy from 46.6% to 73.9%.',
        ),
        stack=('Python', 'OpenAI', 'Streamlit', 'USDA API', 'Google Maps API',
               'Logfire', 'LLM Judge'),
        facts=(
            Fact('256', 'recipes including 55 Asian dishes'),
            Fact('73.9%', 'judge accuracy on 88 labeled cases'),
            Fact('Live', 'deployed on Streamlit Cloud'),
        ),
        standout=(
            'Serves an underserved culinary audience with real nutrition '
            'APIs, live deployment and four measured judge iterations.'
        ),
        repo_url='https://github.com/thetsuwin66/ai-diet-coach-agent',
        demo_url='https://ai-diet-coach-agent-htbjcoo2pylrfhdyv2cjbm.streamlit.app/',
        tags=('agents', 'deployed', 'evaluation'),
        cohort='Cohort 3',
        source='CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; GitHub README',
    ),
    StudentProject(
        slug='ai-learning-os',
        title='AI Learning OS',
        tagline=(
            'Separate saved bookmarks from what you have actually studied '
            'so your personal knowledge base stays honest.'
        ),
        author='Wesley Tan Jia Le',
        problem=(
            'Self-learners accumulate dozens of YouTube videos, articles '
            'and notes in watch-later graveyards that rarely become '
            'structured, retrievable knowledge.'
        ),
        built=(
            'A Streamlit learning copilot with two strict states: a Queue '
            'for unread items and a Knowledge Base for studied material.',
            'Multi-format ingestion for YouTube transcripts, web articles, '
            'Markdown and images via vision LLMs.',
            'A 6-tool agent with hybrid BM25 + dense vector search and an '
            'empty-knowledge-base honesty test.',
        ),
        how=(
            'Exposes 6 tools: add to queue, browse queue, load for '
            'learning, consolidate to knowledge base, search and get '
            'progress.',
            'Only writes material into the knowledge base after an active '
            'learning walkthrough.',
            'Retrieves studied notes with hybrid BM25 plus dense vectors '
            'fused by reciprocal rank fusion.',
            'Tuned chunk size on an eval set (400-word chunks scored 15/15 '
            'versus 12/15 for 600-word chunks) and tests that an empty KB '
            'never invents answers.',
        ),
        stack=('Python', 'OpenAI', 'Streamlit', 'BM25', 'Dense Vectors',
               'BeautifulSoup'),
        facts=(
            Fact('6', 'queue and knowledge-base tools'),
            Fact('15/15', 'retrieval tuning score at 400 words'),
            Fact('Honest', 'empty-KB anti-hallucination test'),
        ),
        standout=(
            'A sharp product insight: keeping unread bookmarks out of the '
            'knowledge base makes retrieval reflect real understanding.'
        ),
        repo_url='https://github.com/wesleytanjiale/ai-learning-os',
        tags=('agents', 'rag', 'education'),
        cohort='Cohort 3',
        source='CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; GitHub README',
    ),
    StudentProject(
        slug='applied-ml-teaching-copilot',
        title='Applied ML Teaching Copilot',
        tagline=(
            'A grounded teaching assistant for Applied ML course materials '
            'that cites exact record ids and admits when coverage is missing.'
        ),
        author='Marco Terán',
        problem=(
            'Students and instructors need a course assistant that answers '
            'strictly from the syllabus materials, cites exact record ids '
            'and refuses to hallucinate topics the course does not cover.'
        ),
        built=(
            'A Pydantic AI copilot over Applied ML course materials with '
            'search, record-by-id lookup and citation formatting.',
            'Explicit insufficiency handling so unsupported questions are '
            'flagged instead of answered from guesswork.',
            'A public Streamlit demo backed by Logfire tracing, manual '
            'labels and calibrated LLM judge alignment.',
        ),
        how=(
            'Indexes Applied ML course documents in minsearch with unique '
            'material identifiers such as aml-001.',
            'Retrieves exact records via Pydantic AI tools before drafting '
            'an answer with citations.',
            'Logs demo sessions to Logfire and runs scenario evaluations '
            'against 33 manually labeled cases.',
            'Calibrated the LLM judge from 0.727 initial accuracy up to '
            '1.0 alignment on the 33-case benchmark.',
        ),
        stack=('Pydantic AI', 'OpenAI', 'minsearch', 'Streamlit', 'Logfire'),
        facts=(
            Fact('1.0', 'calibrated judge alignment on 33 cases'),
            Fact('Cited', 'exact course material ids'),
            Fact('Live', 'deployed on Streamlit Cloud'),
        ),
        standout=(
            'Textbook evaluation discipline: manual labels, judge '
            'calibration and explicit refusal when course materials fall '
            'short.'
        ),
        repo_url='https://github.com/marcoteran/applied-ml-teaching-copilot',
        demo_url='https://applied-ml-teaching-copilot.streamlit.app/',
        tags=('agents', 'education', 'evaluation'),
        cohort='Cohort 3',
        source='CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; GitHub README',
    ),
    StudentProject(
        slug='datawarehouse-agent',
        title='Datawarehouse Agent',
        tagline=(
            'Ask plain-language questions about Dutch Railways station '
            'safety incidents and get traceable, read-only DuckDB SQL answers.'
        ),
        author='Lars van Asseldonk',
        problem=(
            'Operations and station-safety staff regularly need incident '
            'counts from the data warehouse, creating a queue of repetitive '
            'ad-hoc SQL requests for the data team.'
        ),
        built=(
            'A two-agent pipeline: a refinement agent that resolves '
            'ambiguity and a SQL agent that writes and executes read-only '
            'DuckDB queries.',
            'A local DuckDB star schema of Dutch Railways (NS) station '
            'safety incidents across fact and dimension tables.',
            'A Streamlit chat UI and CLI showing live tool calls, the exact '
            'SQL executed and Logfire traces.',
        ),
        how=(
            'Refinement agent checks answerability and asks clarifying '
            'questions on date ranges or station names before handoff.',
            'SQL agent inspects the live DuckDB star schema and retrieves '
            'reference NL-to-SQL examples via minsearch.',
            'Executes generated queries strictly read-only and returns '
            'plain-language answers, SQL, Plotly charts and success flags.',
            'Traces every agent run with Logfire for transparency.',
        ),
        stack=('Pydantic AI', 'OpenAI', 'DuckDB', 'Streamlit', 'minsearch',
               'Plotly', 'Logfire'),
        facts=(
            Fact('2', 'agents: refinement and read-only SQL'),
            Fact('DuckDB', 'star-schema incident warehouse'),
            Fact('Traced', 'live SQL and Logfire visibility'),
        ),
        standout=(
            'Clean separation between question clarification and read-only '
            'SQL execution so non-technical staff can verify every number.'
        ),
        repo_url='https://github.com/larsvasseldonk/datawarehouse_agent',
        tags=('agents', 'sql', 'analytics'),
        cohort='Cohort 3',
        source='CMP ai-buildcamp-3; AI Shipping Blog Cohort 3; GitHub README',
    ),
)
