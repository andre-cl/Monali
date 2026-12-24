from django_tasks import task

from apps.notifications.services import entregar


@task()
def enviar_aviso(delivery_id: int) -> str:
    """Corre en el worker, fuera de la petición que lo originó."""
    return entregar(delivery_id)
