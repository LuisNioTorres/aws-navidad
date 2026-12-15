// Frontend del Centro de Operaciones (JS puro, sin frameworks)
const API = (new URLSearchParams(location.search).get("api") || localStorage.getItem("api") || "") + "/api";
const ESTADOS = ["Pendiente", "En preparacion", "Listo para envio", "Enviado", "Entregado"];
const POR_PAGINA = 25;

const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const hora = (ms) => new Date(ms).toLocaleTimeString("es-EC", { hour12: false });

const st = {
  items: [], pagina: 1, vivo: true, editando: null,
  clave: sessionStorage.getItem("clave") || "",
  incidentesVistos: null, invalidosPrevios: new Set(), flash: new Set(),
};

async function api(ruta, opts = {}) {
  const r = await fetch(API + ruta, {
    ...opts,
    headers: { "content-type": "application/json", "x-clave-elfo": st.clave, ...(opts.headers || {}) },
  });
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(datos.error || r.statusText), { status: r.status });
  return datos;
}

function toast(msg, mal = false) {
  const d = document.createElement("div");
  d.className = "toast" + (mal ? " mal" : "");
  d.innerHTML = msg;
  $("#toasts").append(d);
  setTimeout(() => d.remove(), 6000);
}

// Solicitudes
async function cargarSolicitudes() {
  const items = await api("/solicitudes");
  const invalidos = new Set(items.filter((i) => !i._valido).map((i) => i.id_solicitud));
  // Registros que estaban comprometidos y volvieron a ser legitimos -> destello verde
  st.invalidosPrevios.forEach((id) => { if (!invalidos.has(id)) st.flash.add(id); });
  const previos = new Set(st.items.map((i) => i.id_solicitud));
  if (st.items.length) items.forEach((i) => { if (!previos.has(i.id_solicitud)) st.flash.add(i.id_solicitud); });
  st.invalidosPrevios = invalidos;
  st.items = items;
  pintarKpis();
  pintarTabla();
}

function pintarKpis() {
  const activos = st.items.filter((i) => !i._eliminado);
  const inval = st.items.filter((i) => !i._valido).length;
  const porEstado = Object.fromEntries(ESTADOS.map((e) => [e, 0]));
  let regalos = 0;
  activos.forEach((i) => { porEstado[i.estado_entrega] = (porEstado[i.estado_entrega] || 0) + 1; regalos += Number(i.cantidad) || 0; });
  const k = (v, t, cls = "") => `<div class="kpi ${cls}"><b>${v}</b><span>${t}</span></div>`;
  $("#kpis").innerHTML =
    k(activos.length, "Solicitudes activas") + k(regalos, "Regalos a entregar") +
    ESTADOS.map((e) => k(porEstado[e] || 0, e)).join("") +
    k(inval, "Firmas inválidas", inval ? "alerta" : "");
}

function filtrados() {
  const q = $("#buscar").value.trim().toLowerCase();
  const fe = $("#filtroEstado").value, fp = $("#filtroPais").value;
  return st.items
    .filter((i) => (!fe || i.estado_entrega === fe) && (!fp || i.pais === fp))
    .filter((i) => !q || [i.id_solicitud, i.nombre, i.apellido, i.ciudad, i.regalo, i.pais].join(" ").toLowerCase().includes(q))
    // los comprometidos primero: que el daño salte a la vista
    .sort((a, b) => (a._valido === b._valido ? a.id_solicitud.localeCompare(b.id_solicitud) : a._valido ? 1 : -1));
}

function pintarTabla() {
  const paises = [...new Set(st.items.map((i) => i.pais))].sort();
  const sp = $("#filtroPais");
  if (sp.options.length - 1 !== paises.length) {
    const v = sp.value;
    sp.innerHTML = '<option value="">Todos los países</option>' + paises.map((p) => `<option>${esc(p)}</option>`).join("");
    sp.value = v;
  }
  const lista = filtrados();
  const paginas = Math.max(1, Math.ceil(lista.length / POR_PAGINA));
  st.pagina = Math.min(st.pagina, paginas);
  const vista = lista.slice((st.pagina - 1) * POR_PAGINA, st.pagina * POR_PAGINA);
  $("#filas").innerHTML = vista.map((i) => {
    const cls = [!i._valido && "invalida", i._eliminado && "baja", st.flash.has(i.id_solicitud) && "flash"].filter(Boolean).join(" ");
    return `<tr class="${cls}" data-id="${esc(i.id_solicitud)}">
      <td class="id">${esc(i.id_solicitud)}</td>
      <td>${esc(i.nombre)} ${esc(i.apellido)}</td><td>${esc(i.edad)}</td>
      <td>${esc(i.pais)} · ${esc(i.ciudad)}</td><td>${esc(i.regalo)}</td><td>${esc(i.cantidad)}</td>
      <td>${esc(i.fecha_solicitud)}</td>
      <td><span class="estado e-${esc(String(i.estado_entrega).replaceAll(" ", "-"))}">${esc(i.estado_entrega)}</span></td>
      <td>${i._valido ? '<span class="firma-ok" title="HMAC-SHA256 válida">✔ válida</span>' : '<span class="firma-mal" title="Escritura sin firma legítima">✖ alterado</span>'}</td>
      <td>${i._eliminado ? "" : `<button class="btn mini fantasma" data-ed="${esc(i.id_solicitud)}">Editar</button> <button class="btn mini fantasma" data-del="${esc(i.id_solicitud)}">Baja</button>`}</td>
    </tr>`;
  }).join("") || '<tr><td colspan="10" class="sub">Sin resultados.</td></tr>';
  st.flash.clear();
  $("#paginacion").innerHTML = `${lista.length} registros · página ${st.pagina}/${paginas}
    <button class="btn mini fantasma" data-pag="-1">‹</button><button class="btn mini fantasma" data-pag="1">›</button>`;
}

// Integridad
function pintarIntegridad(v) {
  const p = $("#panelIntegridad");
  p.classList.toggle("ok", v.integro);
  p.classList.toggle("mal", !v.integro);
  $("#sello").textContent = v.integro ? "✔ Íntegro · " + v.total_esperado + " registros" : "✖ Comprometido";
  $("#hEsp").textContent = v.hash_esperado;
  $("#hAct").textContent = v.hash_actual;
  const nombres = { modificado: "modificados", eliminado: "eliminados", intruso: "intrusos", version_antigua: "versiones antiguas" };
  $("#conteo").innerHTML = Object.entries(v.conteo).map(([t, n]) => `<span>${n} ${nombres[t] || t}</span>`).join("");
  $("#problemas").innerHTML = v.problemas.map((x) => {
    const diff = x.cambios.map((c) => `<div class="diff">${esc(c.campo)}: <ins>${esc(c.esperado)}</ins> → <s>${esc(c.actual)}</s></div>`).join("");
    const extra = x.registro ? `<div class="diff">${esc(x.registro.nombre)} ${esc(x.registro.apellido)} · ${esc(x.registro.regalo)} · ${esc(x.registro.ciudad)}</div>` : "";
    return `<li><b>${esc(x.id)}</b><span class="tag">${esc(nombres[x.tipo] || x.tipo).replace(/s$/, "")}</span>${diff}${extra}</li>`;
  }).join("");
}

async function verificar() {
  const b = $("#btnVerificar");
  b.disabled = true;
  try { pintarIntegridad(await api("/integridad")); } catch (e) { toast("Error: " + esc(e.message), true); }
  b.disabled = false;
}

async function restaurar() {
  if (!(await asegurarLogin())) return;
  const b = $("#btnRestaurar");
  b.disabled = true; b.textContent = "⏳ Viajando en el tiempo…";
  const t0 = performance.now();
  try {
    const h = $("#hasta").value;
    const r = await api("/restaurar", { method: "POST", body: JSON.stringify(h ? { hasta: new Date(h).toISOString() } : {}) });
    const seg = ((performance.now() - t0) / 1000).toFixed(1);
    toast(`⏳ Máquina del Tiempo: <b>${r.restaurados.length}</b> restaurados, <b>${r.intrusos_eliminados.length}</b> intrusos eliminados en ${seg}s`);
    pintarIntegridad(r.integridad);
    await cargarSolicitudes();
  } catch (e) { toast("Error: " + esc(e.message), true); }
  b.disabled = false; b.textContent = "⏳ Máquina del Tiempo";
}

// Guardián, incidentes, diario
async function cargarGuardian() {
  const g = await api("/guardian");
  const c = $("#chipGuardian");
  const on = g.estado === "Enabled" || g.estado === "Enabling";
  c.textContent = "🛡 Guardián: " + ({ Enabled: "ACTIVO", Enabling: "ACTIVANDO…", Disabled: "APAGADO", Disabling: "APAGANDO…" }[g.estado] || g.estado);
  c.className = "chip " + (on ? "on" : "off");
}

async function cargarIncidentes() {
  const inc = await api("/incidentes");
  const primera = st.incidentesVistos === null;
  const vistos = st.incidentesVistos || new Set();
  const nuevos = inc.filter((i) => !vistos.has(i.sk));
  if (!primera && nuevos.length) {
    toast(`🛡 <b>Guardián:</b> ${nuevos.length} ataque(s) del Grinch revertidos automáticamente`);
    nuevos.forEach((i) => st.flash.add(i.id));
  }
  st.incidentesVistos = new Set(inc.map((i) => i.sk));
  $("#incidentes").innerHTML = inc.length ? inc.map((i) => {
    const det = (i.cambios || []).map((c) => `${esc(c.campo)}: <s>${esc(c.actual)}</s> → ${esc(c.esperado)}`).join(" · ");
    return `<li class="${!primera && !vistos.has(i.sk) ? "nuevo" : ""}"><time>${esc(i.sk.slice(11, 19))}</time>
      <b>${esc(i.id)}</b> <span class="mal">${esc(i.tipo)}</span> → <span class="ok">${esc(i.accion)}</span>
      <span class="sub">(~${esc(i.latencia_s)}s)</span>${det ? `<div class="diff">${det}</div>` : ""}</li>`;
  }).join("") : '<li class="vacio">Sin incidentes.</li>';
}

async function cargarDiario() {
  const ev = await api("/diario");
  const nom = { INSERT: "alta", MODIFY: "cambio", REMOVE: "borrado físico" };
  $("#diario").innerHTML = ev.length ? ev.map((e) => {
    const ok = e.evento !== "REMOVE" && e.firma_valida;
    return `<li><time>${hora(e.ts_ms)}</time><b>${esc(e.id)}</b> ${nom[e.evento]} ·
      <span class="${ok ? "ok" : "mal"}">${ok ? "firma válida" : "SIN FIRMA LEGÍTIMA"}</span></li>`;
  }).join("") : '<li class="vacio">Sin cambios recientes.</li>';
}

// Login y formulario
async function asegurarLogin() {
  if (st.clave) return true;
  return new Promise((res) => {
    const d = $("#dlgLogin");
    $("#loginError").textContent = "";
    d.showModal();
    d.onclose = async () => {
      if (d.returnValue !== "ok") return res(false);
      st.clave = new FormData($("#formLogin")).get("clave");
      try {
        await api("/login", { method: "POST" });
        sessionStorage.setItem("clave", st.clave);
        pintarLogin(); res(true);
      } catch { st.clave = ""; toast("Clave de elfo incorrecta", true); res(false); }
    };
  });
}
function pintarLogin() { $("#btnLogin").textContent = st.clave ? "🧝 Elfo autenticado" : "🔑 Entrar como elfo"; }

async function abrirForm(item) {
  if (!(await asegurarLogin())) return;
  st.editando = item?.id_solicitud || null;
  $("#formTitulo").textContent = item ? "Editar " + item.id_solicitud : "Nueva solicitud";
  const f = $("#form");
  f.reset();
  $("#formError").textContent = "";
  if (item) {
    for (const [k, v] of Object.entries(item)) if (f.elements[k]) f.elements[k].value = v;
  } else {
    f.elements.fecha_solicitud.value = new Date().toISOString().slice(0, 10);
  }
  $("#dlgForm").showModal();
}

$("#form").addEventListener("submit", async (ev) => {
  if (ev.submitter?.value !== "ok") return;
  ev.preventDefault();
  const datos = Object.fromEntries(new FormData($("#form")));
  try {
    const r = st.editando
      ? await api("/solicitudes/" + st.editando, { method: "PUT", body: JSON.stringify(datos) })
      : await api("/solicitudes", { method: "POST", body: JSON.stringify(datos) });
    $("#dlgForm").close();
    toast(`✔ ${esc(r.id_solicitud)} guardado y firmado`);
    st.flash.add(r.id_solicitud);
    await cargarSolicitudes();
  } catch (e) { $("#formError").textContent = e.message; }
});

// Eventos
document.addEventListener("click", async (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.dataset.pag) { st.pagina += Number(t.dataset.pag); if (st.pagina < 1) st.pagina = 1; pintarTabla(); }
  if (t.dataset.ed) abrirForm(st.items.find((i) => i.id_solicitud === t.dataset.ed));
  if (t.dataset.del) {
    if (!(await asegurarLogin())) return;
    try { await api("/solicitudes/" + t.dataset.del, { method: "DELETE" }); toast("Baja lógica firmada de " + esc(t.dataset.del)); await cargarSolicitudes(); }
    catch (err) { toast("Error: " + esc(err.message), true); }
  }
});
$("#btnVerificar").onclick = verificar;
$("#btnRestaurar").onclick = restaurar;
$("#btnNuevo").onclick = () => abrirForm(null);
$("#btnLogin").onclick = () => { if (st.clave) { st.clave = ""; sessionStorage.removeItem("clave"); pintarLogin(); } else asegurarLogin(); };
$("#chipVivo").onclick = () => { st.vivo = !st.vivo; $("#chipVivo").textContent = st.vivo ? "● En vivo" : "❚❚ Pausado"; $("#chipVivo").classList.toggle("pausa", !st.vivo); };
$("#buscar").oninput = () => { st.pagina = 1; pintarTabla(); };
$("#filtroEstado").onchange = $("#filtroPais").onchange = () => { st.pagina = 1; pintarTabla(); };
$("#filtroEstado").innerHTML += ESTADOS.map((e) => `<option>${e}</option>`).join("");
$("#form").elements.estado_entrega.innerHTML = ESTADOS.map((e) => `<option>${e}</option>`).join("");
pintarLogin();

// Bucle en vivo
let tick = 0;
async function ciclo() {
  if (st.vivo) {
    const tareas = [cargarSolicitudes(), cargarIncidentes(), cargarGuardian()];
    if (tick % 2 === 0) tareas.push(cargarDiario());
    await Promise.allSettled(tareas);
    tick++;
  }
  setTimeout(ciclo, 2500);
}
ciclo().then(verificar);

// Nieve
(() => {
  const c = $("#nieve"), x = c.getContext("2d");
  let copos = [];
  const tam = () => { c.width = innerWidth; c.height = innerHeight; copos = Array.from({ length: Math.min(140, innerWidth / 10) }, () => ({ x: Math.random() * c.width, y: Math.random() * c.height, r: Math.random() * 2 + .6, v: Math.random() * .6 + .25, d: Math.random() * 6 })); };
  tam(); addEventListener("resize", tam);
  (function f() {
    x.clearRect(0, 0, c.width, c.height); x.fillStyle = "#fff";
    for (const p of copos) { p.y += p.v; p.d += .01; p.x += Math.sin(p.d) * .3; if (p.y > c.height) { p.y = -4; p.x = Math.random() * c.width; } x.beginPath(); x.arc(p.x, p.y, p.r, 0, 7); x.fill(); }
    requestAnimationFrame(f);
  })();
})();
