"""API REST de la app (API Gateway HTTP API -> Lambda)."""
import base64
import hmac
import json
import os
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

import firma
import restauracion

ddb = boto3.resource("dynamodb")


def _json(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError(type(o))


def resp(status, cuerpo):
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": json.dumps(cuerpo, default=_json, ensure_ascii=False)}


def autorizado(event):
    clave = (event.get("headers") or {}).get("x-clave-elfo", "")
    return hmac.compare_digest(clave, firma.secreto()["clave_elfo"])


def cuerpo(event):
    b = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        b = base64.b64decode(b).decode()
    return json.loads(b)


def validar(datos, parcial=False):
    limpio = {}
    for k in firma.CAMPOS_NEGOCIO:
        if k == "id_solicitud" or k not in datos:
            continue
        v = str(datos[k]).strip()
        if k in ("edad", "cantidad"):
            if not v.isdigit() or not (0 <= int(v) <= 120):
                raise ValueError("%s debe ser un numero valido" % k)
            limpio[k] = int(v)
        elif k == "estado_entrega":
            if v not in firma.ESTADOS:
                raise ValueError("estado_entrega invalido")
            limpio[k] = v
        else:
            if not v or len(v) > 80:
                raise ValueError("%s es obligatorio (max 80)" % k)
            limpio[k] = v
    if not parcial:
        faltan = [k for k in firma.CAMPOS_NEGOCIO if k != "id_solicitud" and k not in limpio]
        if faltan:
            raise ValueError("Faltan campos: " + ", ".join(faltan))
    return limpio


def listar():
    items = restauracion.escanear()
    for it in items:
        it["_valido"] = firma.es_valido(it)
        it.pop("_firma", None)
    items.sort(key=lambda x: x["id_solicitud"])
    return items


def crear(datos):
    t = restauracion.tabla()
    existentes = [i["id_solicitud"] for i in restauracion.escanear()]
    n = max([int(x.split("-")[1]) for x in existentes if x.startswith("NAV-")] + [0]) + 1
    item = firma.sellar({**validar(datos), "id_solicitud": "NAV-%04d" % n})
    t.put_item(Item=item, ConditionExpression="attribute_not_exists(id_solicitud)")
    return item


def actualizar(id_, datos, baja=False):
    t = restauracion.tabla()
    actual = t.get_item(Key={"id_solicitud": id_}, ConsistentRead=True).get("Item")
    if actual is None:
        return None, "No existe"
    if not firma.es_valido(actual):
        return None, "Registro comprometido (firma invalida). Restaure con la Maquina del Tiempo antes de editar."
    nuevo = {k: v for k, v in actual.items() if k not in ("_firma", "_actualizado")}
    nuevo.update(validar(datos, parcial=True))
    if baja:
        nuevo["_eliminado"] = True
    item = firma.sellar(nuevo)
    # Concurrencia optimista: solo si nadie toco el registro desde que lo leimos.
    t.put_item(Item=item, ConditionExpression="#f = :f",
               ExpressionAttributeNames={"#f": "_firma"}, ExpressionAttributeValues={":f": actual["_firma"]})
    return item, None


def incidentes():
    t = ddb.Table(os.environ["TABLA_INCIDENTES"])
    r = t.query(KeyConditionExpression=Key("pk").eq("INC"), ScanIndexForward=False, Limit=50)
    return r["Items"]


def handler(event, _ctx):
    metodo = event["requestContext"]["http"]["method"]
    ruta = event["rawPath"].rstrip("/")
    partes = ruta.split("/")[2:]  # quita "" y "api"
    try:
        if metodo == "OPTIONS":
            return resp(204, {})
        if partes == ["salud"]:
            return resp(200, {"ok": True})
        if partes == ["login"] and metodo == "POST":
            return resp(200 if autorizado(event) else 401, {"ok": autorizado(event)})
        if partes == ["solicitudes"] and metodo == "GET":
            return resp(200, listar())
        if partes == ["integridad"] and metodo == "GET":
            return resp(200, restauracion.verificar())
        if partes == ["incidentes"] and metodo == "GET":
            return resp(200, incidentes())
        if partes == ["guardian"] and metodo == "GET":
            m = boto3.client("lambda").list_event_source_mappings(
                FunctionName=os.environ["GUARDIAN_FN"])["EventSourceMappings"]
            return resp(200, {"estado": m[0]["State"] if m else "Desconocido"})
        if partes == ["diario"] and metodo == "GET":
            return resp(200, restauracion.ultimos_eventos())

        # ----- operaciones de escritura: requieren clave de elfo
        if not autorizado(event):
            return resp(401, {"error": "Clave de elfo requerida"})
        if partes == ["solicitudes"] and metodo == "POST":
            return resp(201, crear(cuerpo(event)))
        if len(partes) == 2 and partes[0] == "solicitudes" and metodo in ("PUT", "DELETE"):
            item, err = actualizar(partes[1], cuerpo(event) if metodo == "PUT" else {}, baja=metodo == "DELETE")
            return resp(409 if err else 200, {"error": err} if err else item)
        if partes == ["restaurar"] and metodo == "POST":
            hasta = cuerpo(event).get("hasta")
            res = restauracion.restaurar(hasta)
            res["integridad"] = restauracion.verificar()
            return resp(200, res)
        return resp(404, {"error": "Ruta no encontrada"})
    except ValueError as e:
        return resp(400, {"error": str(e)})
    except ddb.meta.client.exceptions.ConditionalCheckFailedException:
        return resp(409, {"error": "El registro cambio mientras lo editabas. Recarga."})
