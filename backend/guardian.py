"""El Guardian del Polo Norte: deteccion y auto-reversion en tiempo real.

Escucha el DynamoDB Stream. Si aparece un cambio sin firma valida (escritura directa
del Grinch) o un borrado fisico, devuelve el registro a su ultima version legitima,
registra el incidente y avisa al equipo por Amazon SNS. Sus propias escrituras van
firmadas, por lo que no se dispara a si mismo.
"""
import os
import time
from datetime import datetime, timedelta, timezone

import boto3

import firma
import restauracion
from restauracion import des

ddb = boto3.resource("dynamodb")
sns = boto3.client("sns")


def _tipo(evento):
    return {"INSERT": "insercion", "MODIFY": "modificacion", "REMOVE": "eliminacion"}[evento]


def handler(event, _ctx):
    tabla = ddb.Table(os.environ["TABLA"])
    incidentes_tbl = ddb.Table(os.environ["TABLA_INCIDENTES"])
    esperado = None
    incidentes = []

    for r in event["Records"]:
        d = r["dynamodb"]
        nuevo, viejo = des(d.get("NewImage")), des(d.get("OldImage"))
        if r["eventName"] != "REMOVE" and firma.es_valido(nuevo):
            continue  # cambio legitimo
        id_ = d["Keys"]["id_solicitud"]["S"]
        actual = tabla.get_item(Key={"id_solicitud": id_}, ConsistentRead=True).get("Item")
        if actual is not None and firma.es_valido(actual):
            continue  # ya fue reparado

        bueno = viejo if viejo and firma.es_valido(viejo) else None
        if bueno is None:
            if esperado is None:
                esperado = restauracion.estado_esperado()
            bueno = esperado.get(id_)

        if bueno is not None:
            tabla.put_item(Item=bueno)
            accion = "restaurado"
        elif actual is not None:
            tabla.delete_item(Key={"id_solicitud": id_})
            accion = "intruso eliminado"
        else:
            continue

        latencia = max(0, time.time() - float(d["ApproximateCreationDateTime"]))
        inc = {
            "pk": "INC",
            "sk": "%s#%s" % (firma.ahora_iso(), id_),
            "id": id_,
            "tipo": _tipo(r["eventName"]),
            "accion": accion,
            "cambios": firma.diferencias(bueno, nuevo) if r["eventName"] == "MODIFY" else [],
            "latencia_s": str(round(latencia, 1)),
            "expira": int((datetime.now(timezone.utc) + timedelta(days=7)).timestamp()),
        }
        incidentes_tbl.put_item(Item=inc)
        incidentes.append(inc)
        print({"GUARDIAN": accion, "id": id_, "tipo": inc["tipo"]})

    if incidentes:
        lineas = []
        for i in incidentes:
            det = ", ".join("%s: '%s' -> '%s'" % (c["campo"], c["actual"], c["esperado"]) for c in i["cambios"])
            lineas.append("- %s | %s | %s %s" % (i["id"], i["tipo"], i["accion"], ("(" + det + ")") if det else ""))
        sns.publish(
            TopicArn=os.environ["TOPIC_ARN"],
            Subject="Guardian: ataque del Grinch neutralizado (%d registros)" % len(incidentes),
            Message=(
                "El Guardian del Polo Norte detecto escrituras sin firma valida en la tabla de solicitudes\n"
                "y las revirtio automaticamente a su ultima version legitima.\n\n"
                + "\n".join(lineas)
                + "\n\nNingun nino se queda sin regalo. -- Operacion Navidad en la Nube"
            ),
        )
