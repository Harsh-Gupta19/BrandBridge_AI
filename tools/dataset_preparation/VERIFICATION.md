# Verification notes

Checks performed during implementation on the local development machine:

| Check | Result |
|---|---|
| `python -m tools.dataset_preparation.tests` | 33 passed (21 preparation/split-inference tests plus inherited classifier contracts) |
| Classifier portable/storage/workspace unittest suites | 42 passed, including explicit review-origin selection and retained dataset preference |
| Annotation suite, using `backend/.venv-embeddings/bin/python` | 37 passed, including cross-task reviewed selection and shared creator snapshot preservation |
| Console unittest discovery | 18 passed, including saved-split runner registration |
| Backend offline migration-contract pytest | 1 passed; linear head 0015 and generated split DDL verified |
| Ruff with `backend/pyproject.toml` on new modules/migration and updated migration harness | Passed |
| `git diff --check` | Passed |
| Read-only local PostgreSQL preview | Passed; no source/dataset/reference/split records written |

The read-only preview found 4,624 nonblank captions from 4,986 content records
(362 blank/null), with 137 creators and 135 connected groups. Using mixed-origin
reference eligibility, Topic coverage was 4,365 and Purpose coverage was 4,296.
Default seed/ratios gave Train 3,195, Development 716, Test 713. Validation found no
creator/duplicate overlap and exactly-once membership. These are a preview, not a
saved split, and current data/selection changes can change these counts.

All 4,624 Saved annotation decisions observed were AI-assisted. An independent-only
reference would exclude them. Missing dimension labels must remain unavailable.

## Environment limitations and outstanding manual checks

The broad backend pytest command initially could not load its shared conftest
because the Conda environment lacks `google_auth_oauthlib`. Selected non-API tests
were run without that conftest. Conda's SQLite also rejected an existing
`DEFAULT now()` fixture. Using the newer SQLite in the embeddings environment,
with pytest/Alembic available from the existing Conda test packages, the migration,
portable embedding and text embedding selection reached **21 passed, 1 failed**.
The failure was existing
`test_dimension_constraint_and_atomic_rollback`: a NumPy `(384,)` vs `(2,)`
shape comparison in SQLAlchemy/pgvector raises ValueError before the test's expected
IntegrityError. No embedding production code was changed for this task.

The new migration was not applied to the application database. Live PostgreSQL
split persistence/advisory-lock concurrency and a complete upgrade/downgrade were
not exercised: use a dedicated TEST_DATABASE_URL for the repository's integration
suite. Source SQL queries and the new preview were exercised read-only against
local PostgreSQL. SQLite transaction tests and offline PostgreSQL DDL are not a
substitute for that integration check.

The native macOS Tk window and browser report opening were not launched. A manual
trial should cover refresh, source workspace launch, selection, background preview,
report display, explicit freeze and re-export. No model download, expensive
inference or fine-tuning was performed.
