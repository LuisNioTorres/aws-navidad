# Navidad en la Nube - Registros a prueba del Grinch

**MEGATHLON 2026: Reto Cloud - AWS Student Builder Group at UCSG**

Una aplicación web en AWS para gestionar las solicitudes navideñas del dataset oficial (destinatarios, regalos y estado de entrega). Si los datos se modifican o se borran sin autorización, la app **lo detecta, recupera los datos y comprueba su integridad**. Además tiene un **Guardián** que revierte los sabotajes por sí solo y avisa por correo.

**App desplegada:** https://d3g4qp179e9nfm.cloudfront.net (región us-east-2, Ohio)

---

## El problema
El Grinch consiguió unas **credenciales IAM filtradas** y entra **directo a DynamoDB**, sin pasar por la app. Cambia regalos, cantidades y estados, y borra registros. Una app tradicional ni se entera, porque el cambio nunca pasó por su API.

## Solución

| Capa | Qué hace | Servicio AWS |
|------|----------|--------------|
| **Firma de integridad** | Cada registro lleva una firma HMAC-SHA256 calculada con una clave que solo conoce la app. Si alguien cambia un campo por fuera, la firma deja de coincidir. | Secrets Manager + Lambda |
| **Diario inmutable** | Cada cambio de la tabla (legítimo o no) se guarda en S3 con **Object Lock** (modo GOVERNANCE, retención de 1 día), indicando si traía firma válida. El Grinch no puede editarlo ni borrarlo; solo un administrador con el permiso especial de bypass podría hacerlo. | DynamoDB Streams + Lambda + S3 Object Lock |
| **Máquina del Tiempo** | Reconstruye el estado correcto (línea base + eventos firmados del diario), lo compara con la tabla y restaura **solo** lo alterado. También permite volver a un instante concreto. Además, la tabla tiene **PITR** (recuperación a un punto en el tiempo). | Lambda + S3 + DynamoDB PITR |
| **Guardián** (funcionalidad adicional) | Escucha el Stream de la tabla. Si llega un cambio sin firma válida, lo **revierte en segundos**, registra el incidente y envía un **correo de alerta**. | DynamoDB Streams + Lambda + SNS |

**Regla clave:** en la app nunca se borra físicamente. Un borrado legítimo es una **baja lógica firmada** (`_eliminado`). Por eso **todo borrado físico es sabotaje** por definición.

## Arquitectura

```mermaid
flowchart LR
    U[Usuario / Elfo] --> CF[CloudFront]
    CF -->|/| S3W[S3 - sitio web]
    CF -->|/api/*| API[API Gateway HTTP]
    API --> LA[λ Api]
    LA -->|lee clave HMAC| SM[Secrets Manager]
    LA <--> DDB[(DynamoDB solicitudes<br/>PITR + Streams)]
    G[Grinch<br/>credenciales filtradas] -.->|escribe directo| DDB
    DDB -->|Stream| LD[λ Diario]
    LD --> S3D[(S3 diario<br/>Object Lock)]
    DDB -->|Stream| LG[λ Guardián]
    LG -->|revierte| DDB
    LG --> INC[(DynamoDB incidentes)]
    LG --> SNS[SNS] --> MAIL[Correo del equipo]
    LA -->|Máquina del Tiempo| S3D
```

Todo se crea con **AWS SAM** (`template.yaml`) en un solo despliegue: infraestructura como código.

### Servicios usados
- **Amazon DynamoDB:** tabla de solicitudes (PITR, Streams, protección contra borrado) y tabla de incidentes (con TTL).
- **AWS Lambda (Python 3.12, arm64):** `api`, `diario` y `guardian`.
- **Amazon API Gateway (HTTP API):** la API REST `/api/*`.
- **Amazon S3:** sitio web estático y diario inmutable con **Object Lock** (modo GOVERNANCE).
- **Amazon CloudFront** con OAC: una sola URL HTTPS para la web y la API.
- **AWS Secrets Manager:** clave HMAC y clave de elfo.
- **Amazon SNS:** alertas por correo.
- **AWS IAM:** usuario `grinch-filtrado`, que simula las credenciales robadas.
- **AWS CloudFormation / SAM:** despliegue de todo lo anterior.

## Estructura del repositorio
```
template.yaml          Infraestructura (SAM)
backend/
  api.py               API: solicitudes (CRUD), integridad, restaurar, incidentes, Guardián
  firma.py             Firma HMAC por registro y hash global
  restauracion.py      Máquina del Tiempo: estado esperado, verificación, restauración
  diario.py            Stream → diario inmutable en S3
  guardian.py          Revierte cambios no firmados + incidente + SNS
frontend/              index.html, styles.css, app.js (JavaScript puro)
scripts/
  desplegar.sh         Compila, despliega y publica la web
  cargar_dataset.py    Carga y firma las 1000 solicitudes del CSV
  grinch.py            Simula el ataque con las credenciales filtradas
  guardian_ctl.py      Activa o desactiva el Guardián (on | off | estado)
  reset_demo.py        Deja todo listo para repetir la demo
data/dataset.csv       Dataset oficial (1000 solicitudes)
```

## API
| Método | Ruta | Descripción |
|--------|------|-------------|
| GET | `/api/salud` | Estado del servicio |
| POST | `/api/login` | Valida la clave de elfo |
| GET | `/api/solicitudes` | Lista las solicitudes |
| POST / PUT / DELETE | `/api/solicitudes[/{id}]` | Crear, editar y dar de baja (firmado). Requiere el header `x-clave-elfo` |
| GET | `/api/integridad` | Verifica todos los registros contra el estado esperado |
| POST | `/api/restaurar` | Máquina del Tiempo (opcional: `hasta` en ISO-8601) |
| GET | `/api/incidentes` | Incidentes registrados por el Guardián |
| GET | `/api/guardian` | Indica si el Guardián está activo |
| GET | `/api/diario` | Últimos eventos del diario inmutable |

## Cómo desplegarlo
Requisitos: AWS CLI configurado, AWS SAM CLI y Python 3.

```bash
python3 -m venv .venv && .venv/bin/pip install boto3
SAM_PARAMS="ClaveElfo=<clave> CorreoAlertas=<correo>" scripts/desplegar.sh
.venv/bin/python scripts/cargar_dataset.py
```
Después confirma la suscripción de SNS en el correo que llega.

## Guion de la demo
1. **Todo en orden:** la app muestra las 1000 solicitudes y el sello de integridad en verde.
2. **Ataque 1:** `scripts/grinch.py` usa las credenciales filtradas para modificar y borrar registros directo en DynamoDB. La app no lo frena: esa es la **falla real**.
3. **Detección:** con "Verificar integridad" el sello se pone en rojo y aparece la lista exacta de registros alterados y borrados.
4. **Recuperación:** la **Máquina del Tiempo** restaura los datos y la integridad vuelve a verde.
5. **Corrección en vivo:** activamos el disparador del **Guardián** en la consola de AWS.
6. **Ataque 2:** el Guardián revierte los cambios en segundos, registra el incidente y llega el correo de alerta.

## Equipo
- Francisco Palma
- Christian Castro
- Luis Torres

Universidad Católica de Santiago de Guayaquil - AWS Student Builder Group at UCSG
