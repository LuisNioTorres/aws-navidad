"""EL GRINCH ATACA. Usa una credencial IAM "filtrada" para escribir DIRECTO en DynamoDB,
saltandose la app: modifica registros, borra otros e inserta uno falso.
Uso: python scripts/grinch.py [--modificar 4] [--borrar 3] [--semilla 25]"""
import argparse
import random
import time

import boto3

from _comun import salidas

ap = argparse.ArgumentParser()
ap.add_argument("--modificar", type=int, default=4)
ap.add_argument("--borrar", type=int, default=3)
ap.add_argument("--semilla", type=int, default=None)
args = ap.parse_args()

s = salidas()
grinch = boto3.Session(aws_access_key_id=s["GrinchAccessKeyId"],
                       aws_secret_access_key=s["GrinchSecretAccessKey"],
                       region_name=boto3.Session().region_name)
VERDE, ROJO, FIN = "\033[92m", "\033[91m", "\033[0m"
print(VERDE + r"""
   _____      _            _       
  / ____|    (_)          | |      
 | |  __ _ __ _ _ __   ___| |__    
 | | |_ | '__| | '_ \ / __| '_ \   
 | |__| | |  | | | | | (__| | | |  
  \_____|_|  |_|_| |_|\___|_| |_|  ataca el Polo Norte
""" + FIN)
ident = grinch.client("sts").get_caller_identity()
print("Identidad usada: %s%s%s\n" % (ROJO, ident["Arn"], FIN))

tabla = grinch.resource("dynamodb").Table(s["Tabla"])
items, kw = [], {}
while True:
    r = tabla.scan(**kw)
    items += r["Items"]
    if "LastEvaluatedKey" not in r:
        break
    kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
vivos = [i for i in items if not i.get("_eliminado")]
rnd = random.Random(args.semilla)
victimas = rnd.sample(vivos, args.modificar + args.borrar)

SABOTAJES = [
    ("ciudad", "Monte Crumpit (cueva del Grinch)"),
    ("regalo", "Carbon"),
    ("estado_entrega", "Entregado"),
    ("cantidad", 0),
]
for i, v in enumerate(victimas[:args.modificar]):
    campo, valor = SABOTAJES[i % len(SABOTAJES)]
    tabla.update_item(Key={"id_solicitud": v["id_solicitud"]},
                      UpdateExpression="SET #c = :v", ExpressionAttributeNames={"#c": campo},
                      ExpressionAttributeValues={":v": valor})
    print("%s[MODIFICADO]%s %s  %s: '%s' -> '%s'" % (ROJO, FIN, v["id_solicitud"], campo, v.get(campo), valor))
    time.sleep(0.3)
for v in victimas[args.modificar:]:
    tabla.delete_item(Key={"id_solicitud": v["id_solicitud"]})
    print("%s[ELIMINADO]%s  %s  (%s %s, %s)" % (ROJO, FIN, v["id_solicitud"], v["nombre"], v["apellido"], v["regalo"]))
    time.sleep(0.3)
tabla.put_item(Item={"id_solicitud": "NAV-9999", "nombre": "Grinch", "apellido": "Verde",
                     "edad": 53, "pais": "Whoville", "ciudad": "Monte Crumpit",
                     "regalo": "Todos los regalos", "cantidad": 999,
                     "fecha_solicitud": "2026-12-24", "estado_entrega": "Listo para envio",
                     "_eliminado": False})
print("%s[INSERTADO]%s  NAV-9999  solicitud falsa: 'Todos los regalos' x999" % (ROJO, FIN))
print("\nJa! La Navidad esta arruinada... o no?")
