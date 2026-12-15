"""Utilidades compartidas por los scripts: lee las salidas del stack y prepara el entorno."""
import os
import sys

import boto3

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "backend"))
STACK = os.environ.get("STACK", "navidad-nube")


def salidas():
    cf = boto3.client("cloudformation")
    st = cf.describe_stacks(StackName=STACK)["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in st.get("Outputs", [])}


def preparar_entorno():
    s = salidas()
    os.environ.update({
        "TABLA": s["Tabla"], "TABLA_INCIDENTES": s["TablaIncidentes"],
        "BUCKET_DIARIO": s["BucketDiario"], "SECRET_ARN": s["SecretArn"],
        "TOPIC_ARN": s["TopicArn"],
    })
    return s
