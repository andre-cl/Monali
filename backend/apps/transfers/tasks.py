from django_tasks import task

from apps.transfers.services import create_backup


@task()
def respaldar(actor_id: int | None) -> str:
    """El botón "Respaldar ahora": corre en el worker, fuera de la petición."""
    return create_backup(actor_id)
