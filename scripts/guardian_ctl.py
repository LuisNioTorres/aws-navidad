"""Enciende o apaga el Guardian (event source mapping del Stream).
Respaldo por si la consola esta lenta durante la demo.  Uso: python scripts/guardian_ctl.py on|off|estado"""
import sys

import boto3

from _comun import salidas


def _mapping():
    lam = boto3.client("lambda")
    fn = salidas()["GuardianFunction"]
    return lam, lam.list_event_source_mappings(FunctionName=fn)["EventSourceMappings"][0]


def cambiar(encender):
    lam, m = _mapping()
    lam.update_event_source_mapping(UUID=m["UUID"], Enabled=encender)
    print("Guardian:", "ENCENDIENDO" if encender else "APAGANDO", "(", m["UUID"], ")")


if __name__ == "__main__":
    op = sys.argv[1] if len(sys.argv) > 1 else "estado"
    if op == "estado":
        print("Guardian:", _mapping()[1]["State"])
    else:
        cambiar(op == "on")
