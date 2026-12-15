"""Firma HMAC-SHA256 de cada registro y huella global de la tabla.

Toda escritura legitima (app, Guardian, Maquina del Tiempo) sella el registro con
una firma calculada con una clave guardada en AWS Secrets Manager. Quien escriba
directo en DynamoDB sin esa clave (el Grinch) no puede producir una firma valida.
"""
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from decimal import Decimal

import boto3

CAMPOS_NEGOCIO = [
    "id_solicitud", "nombre", "apellido", "edad", "pais", "ciudad",
    "regalo", "cantidad", "fecha_solicitud", "estado_entrega",
]
# Metadatos tambien firmados: evitan reutilizar firmas viejas o "revivir" bajas.
CAMPOS_FIRMADOS = CAMPOS_NEGOCIO + ["_actualizado", "_eliminado"]
ESTADOS = ["Pendiente", "En preparacion", "Listo para envio", "Enviado", "Entregado"]

_secreto = None


def secreto():
    global _secreto
    if _secreto is None:
        sm = boto3.client("secretsmanager")
        _secreto = json.loads(sm.get_secret_value(SecretId=os.environ["SECRET_ARN"])["SecretString"])
    return _secreto


def ahora_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _norm(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, Decimal):
        return str(int(v)) if v == v.to_integral_value() else str(v)
    return str(v)


def canonico(item):
    return json.dumps({k: _norm(item.get(k)) for k in CAMPOS_FIRMADOS},
                      sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def firmar(item):
    clave = secreto()["hmac"].encode()
    return hmac.new(clave, canonico(item).encode("utf-8"), hashlib.sha256).hexdigest()


def es_valido(item):
    f = (item or {}).get("_firma")
    return bool(f) and hmac.compare_digest(str(f), firmar(item))


def sellar(item):
    """Marca la hora, normaliza y firma un registro legitimo."""
    item = dict(item)
    item.setdefault("_eliminado", False)
    item["_actualizado"] = item.get("_actualizado") or ahora_iso()
    for k in ("edad", "cantidad"):
        if k in item and item[k] not in (None, ""):
            item[k] = Decimal(int(item[k]))
    item["_firma"] = firmar(item)
    return item


def hash_global(items):
    """SHA-256 de toda la tabla (orden canonico): una sola huella comparable."""
    h = hashlib.sha256()
    for it in sorted(items, key=lambda x: x["id_solicitud"]):
        h.update(canonico(it).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def diferencias(esperado, actual):
    out = []
    for k in CAMPOS_NEGOCIO + ["_eliminado"]:
        a, b = _norm((esperado or {}).get(k)), _norm((actual or {}).get(k))
        if a != b:
            out.append({"campo": k, "esperado": a, "actual": b})
    return out
