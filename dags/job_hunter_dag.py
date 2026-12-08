import os, sys
from datetime import datetime, timedelta
from airflow.decorators import dag, task
from airflow.exceptions import AirflowFailException

APP = "/opt/airflow/app"

def _load():
    sys.path.insert(0, APP)
    os.chdir(APP)
    import main
    return main

@dag(
    dag_id="job_hunter",
    schedule="0 9 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=10)},
    description="hunt (recherche + CV + lettre) -> send (envoi des candidatures approuvées)",
)
def job_hunter():
    @task(execution_timeout=timedelta(hours=1))
    def hunt():
        try:
            _load().cmd_hunt()
        except Exception as exc:
            # Quota/auth/schema errors are permanent; network/service failures
            # remain task failures and use Airflow's single delayed retry.
            if exc.__class__.__name__ == "BrainPermanentError":
                raise AirflowFailException(str(exc)) from exc
            raise

    @task(execution_timeout=timedelta(hours=2))
    def send():
        _load().cmd_send()

    hunt() >> send()

job_hunter()
