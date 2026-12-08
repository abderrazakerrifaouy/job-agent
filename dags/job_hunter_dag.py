import os, sys
from datetime import timedelta

import pendulum
from airflow.decorators import dag, task
from airflow.exceptions import AirflowFailException
from airflow.utils.trigger_rule import TriggerRule

APP = "/opt/airflow/app"

def _load():
    sys.path.insert(0, APP)
    os.chdir(APP)
    import main
    return main

@dag(
    dag_id="job_hunter",
    schedule="0 9 * * *",
    start_date=pendulum.datetime(2026, 1, 1, tz="Africa/Casablanca"),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=10)},
    description="hunt (recherche + CV + lettre) -> send (envoi des candidatures approuvées)",
)
def job_hunter():
    @task(execution_timeout=timedelta(hours=1))
    def hunt():
        agent = _load()
        try:
            agent.cmd_hunt()
        except agent.brain.BrainPermanentError as exc:
            raise AirflowFailException(str(exc)) from exc

    @task(execution_timeout=timedelta(hours=2), trigger_rule=TriggerRule.ALL_DONE)
    def send():
        _load().cmd_send()

    @task(trigger_rule=TriggerRule.ONE_FAILED, retries=0)
    def report_hunt_failure():
        raise AirflowFailException("La recherche a échoué. Consulte le journal de la tâche hunt.")

    search = hunt()
    search >> send()
    search >> report_hunt_failure()

job_hunter()
