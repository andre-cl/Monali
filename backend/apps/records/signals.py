"""Limpieza al suprimir pacientes (monali_suprimir_vencidos).

- Un expediente que se queda sin pacientes se borra con sus llaves y adjuntos.
- Uno compartido que conserva pacientes queda OCULTO (Record.blocked_at): tiene datos de
  quien ejerció ARCO y no se pueden separar en el servidor.
- Los archivos se borran solo si la transacción se confirma.
"""

from typing import Any

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from apps.crypto.models import RecordKey
from apps.records.models import Attachment, Record, RecordPatient
from apps.records.storage import storage


@receiver(post_delete, sender=RecordPatient)
def delete_or_hide_record(sender: Any, instance: RecordPatient, **kwargs: Any) -> None:
    record = Record.unscoped.filter(pk=instance.record_id).first()
    if record is None:
        return
    if RecordPatient.unscoped.filter(record=record).exists():
        Record.unscoped.filter(pk=record.pk).update(blocked_at=timezone.now())
    else:
        # Primero marcado: los triggers dejan borrar notas firmadas y anexos solo así (ARCO).
        Record.unscoped.filter(pk=record.pk).update(blocked_at=timezone.now())
        RecordKey.unscoped.filter(record_uid=record.uid).delete()
        record.delete()


@receiver(post_delete, sender=Attachment)
def delete_attachment_file(sender: Any, instance: Attachment, **kwargs: Any) -> None:
    path = instance.path
    transaction.on_commit(lambda: storage().delete(path))
