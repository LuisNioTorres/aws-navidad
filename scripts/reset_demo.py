"""Deja el escenario de la demo listo: datos legitimos restaurados, incidentes limpios
y el Guardian APAGADO (para mostrar la falla).  Uso: python scripts/reset_demo.py"""
import boto3

from _comun import preparar_entorno

s = preparar_entorno()
import restauracion  # noqa: E402
import guardian_ctl  # noqa: E402

guardian_ctl.cambiar(False)
r = restauracion.restaurar()
print("Restaurados: %d | intrusos eliminados: %d" % (len(r["restaurados"]), len(r["intrusos_eliminados"])))
t = boto3.resource("dynamodb").Table(s["TablaIncidentes"])
with t.batch_writer() as bw:
    for it in t.scan()["Items"]:
        bw.delete_item(Key={"pk": it["pk"], "sk": it["sk"]})
print("Incidentes limpiados.")
v = restauracion.verificar()
print("Integridad:", "OK" if v["integro"] else v["conteo"], "| huella", v["hash_actual"][:16])
