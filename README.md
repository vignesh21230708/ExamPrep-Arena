# ExamPrep Arena

A responsive, SQLite-backed Flask web application for **SSC CHSL Tier-I** competitive-exam preparation featuring original practice drills, transparently attributed previous-year question (PYQ) archives, full exam-pattern mock tests, and student progress tracking.

## Features
- **Original Aptitude Practice (`/practice`)**: 48 original MCQs across all 4 SSC CHSL Tier-I sections (`General Intelligence`, `General Awareness`, `Quantitative Aptitude`, `English Language`) and 3 difficulty levels (`Beginner`, `Intermediate`, `Advanced`) with instant grading and explanations.
- **SSC CHSL PYQ Archive (`/pyqs`)**: 32 independently rewritten Tier-I exam concepts organized by exam year (`2021`–`2024`), tier, section, and topic with transparent provenance labels.
- **Exam-Pattern Mock Tests (`/mock`)**: Dedicated 100-question mock bank supporting:
  - **Full-Length Tier-I Mock** (100 Qs, 60 min, 200 marks)
  - **Quick Sprint Mock** (20 Qs, 12 min, 40 marks)
  - **Sectional Mock** (25 Qs, 15 min, 50 marks)
  - Live countdown timer with auto-submit, question palette, mark-for-review flags, official **+2.0 / -0.50** negative marking, and full solution review.
- **Student Progress Tracking (`/progress`)**: Tracks overall accuracy, section-wise mastery, category & difficulty breakdown, weak topics, mock score trend charts (zero-dependency HTML5 Canvas), recent activity, and progress reset.

## Project Structure
```text
ExamPrep Arena/
├── app.py                      # Flask app factory & entry point
├── config.py                   # Configuration & SSC CHSL Tier-I presets
├── requirements.txt            # Dependencies (Flask)
├── database/
│   ├── db.py                   # SQLite schema, queries & mock scoring
│   └── seed.py                 # Idempotent question bank seeder
├── data/
│   ├── original_questions.py   # Original practice bank (48 Qs)
│   ├── pyq_questions.py        # SSC CHSL Tier-I PYQ archive bank (32 Qs)
│   └── mock_questions.py       # Dedicated mock test bank (100 Qs)
├── routes/
│   ├── _helpers.py             # Shared single-question validation helper
│   ├── main_routes.py          # Home dashboard
│   ├── practice_routes.py      # Original practice UI & APIs
│   ├── pyq_routes.py           # PYQ explorer UI & APIs
│   ├── mock_routes.py          # Mock lobby, exam runner & results
│   └── progress_routes.py      # Progress analytics & reset APIs
├── templates/                  # Jinja2 HTML templates
├── static/                     # CSS and vanilla JavaScript
└── tests/                      # Python unittest suites
```

## Setup & Run Locally
```powershell
python -m pip install -r requirements.txt
python app.py
```
Then open `http://127.0.0.1:5000` in your browser.

## Run Automated Tests
```powershell
python -m unittest discover -s tests -v
```
