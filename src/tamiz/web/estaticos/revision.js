const $ = (id) => document.getElementById(id);
const crear = (etiqueta, propiedades = {}, ...hijos) => {
  const nodo = Object.assign(document.createElement(etiqueta), propiedades);
  nodo.append(...hijos);
  return nodo;
};
const mb = (octetos) => `${(octetos / 1e6).toFixed(1)} MB`;
const ESTADOS = { c: "conservar", d: "descartar", r: "revisar", a: null };

let grupos = [];
let actual = null;
let seleccion = [];
let comparacion = null;

async function pedir(ruta, cuerpo) {
  const opciones = cuerpo && {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo),
  };
  const respuesta = await fetch(ruta, opciones);
  if (!respuesta.ok) throw new Error(`${ruta}: ${respuesta.status}`);
  return respuesta.json();
}

const visibles = () => grupos.filter((g) => {
  if ($("filtro").value === "por_revisar") return g.por_revisar > 0;
  if ($("filtro").value === "intactos") return !g.tocado;
  return true;
});

async function cargarLista() {
  grupos = await pedir("/api/grupos");
  const total = grupos.reduce((suma, g) => suma + g.recuperable, 0);
  $("totales").textContent = `${grupos.length} grupos · ${mb(total)} recuperables`;
  $("lista").replaceChildren(...visibles().map((g) => {
    const texto = crear("span", {}, `Grupo ${g.grupo}`,
      crear("small", { textContent: `${g.archivos} archivos · ${mb(g.recuperable)}` }));
    if (g.por_revisar) {
      texto.append(crear("small", { className: "aviso", textContent: `${g.por_revisar} por revisar` }));
    }
    const boton = crear("button", { onclick: () => abrir(g.grupo) },
      crear("img", { src: `/miniatura/${g.portada}`, alt: "", loading: "lazy" }), texto);
    boton.dataset.grupo = g.grupo;
    boton.ariaCurrent = String(actual?.grupo === g.grupo);
    return boton;
  }));
}

async function abrir(numero) {
  actual = await pedir(`/api/grupos/${numero}`);
  seleccion = [];
  pintar();
  for (const boton of $("lista").children) {
    const activo = Number(boton.dataset.grupo) === numero;
    boton.ariaCurrent = String(activo);
    if (activo) boton.scrollIntoView({ block: "nearest" });
  }
}

function describir(a) {
  const m = a.medicion;
  const datos = [`${a.ancho}×${a.alto}`, a.codec, mb(a.tamano)];
  if (a.duracion) datos.splice(1, 0, `${a.duracion.toFixed(1)} s`);
  if (!m.puntaje) return datos.join(" · ");
  datos.push(`nota ${m.puntaje.toFixed(2)}`);
  if (m.detalle < 0.75) datos.push(`detalle real ${Math.round(100 * m.detalle)} %`);
  if (m.superposicion > 0.005) datos.push(`rótulos ${(100 * m.superposicion).toFixed(1)} %`);
  if (m.encuadre < 0.85) datos.push(`encuadre ${Math.round(100 * m.encuadre)} %`);
  if (m.relleno) datos.push("fondo de relleno");
  if (m.alterada) datos.push("espejo o color distinto al resto");
  return datos.join(" · ");
}

function tarjeta(a) {
  const boton = (texto, accion, pulsado) => {
    const nodo = crear("button", {
      textContent: texto, onclick: (e) => { e.stopPropagation(); accion(); },
    });
    if (pulsado !== undefined) nodo.ariaPressed = String(pulsado);
    return nodo;
  };
  const acciones = ["conservar", "descartar", "revisar"].map((estado) =>
    boton(estado[0].toUpperCase() + estado.slice(1), () => decidir([a.id], estado), a.estado === estado));
  if (a.manual) acciones.push(boton("Automático", () => decidir([a.id], null)));
  if (actual.archivos.length > 1) acciones.push(boton("No es copia", () => separar(a.id)));
  const nodo = crear("article", { onclick: () => seleccionar(a.id), tabIndex: 0 },
    crear("img", { src: `/miniatura/${a.id}`, alt: "", loading: "lazy" }),
    crear("div", { className: "cuerpo" },
      crear("span", { className: "ruta", textContent: a.ruta }),
      crear("span", { className: "datos", textContent: describir(a) }),
      crear("span", {},
        crear("span", {
          className: `estado ${a.estado}`, textContent: a.estado + (a.manual ? " (decisión tuya)" : ""),
        }), `: ${a.motivo}`)),
    crear("div", { className: "acciones" }, ...acciones));
  nodo.onkeydown = (e) => { if (e.key === "Enter" && e.target === nodo) seleccionar(a.id); };
  nodo.ariaSelected = String(seleccion.includes(a.id));
  return nodo;
}

function pintar() {
  $("titulo").textContent = `Grupo ${actual.grupo} · ${actual.archivos.length} archivos`;
  $("tarjetas").replaceChildren(...actual.archivos.map(tarjeta));
}

function seleccionar(id) {
  seleccion = seleccion.includes(id) ? seleccion.filter((x) => x !== id) : [...seleccion, id];
  pintar();
}

async function decidir(ids, estado) {
  for (const id of ids) await pedir("/api/decidir", { id, estado });
  await refrescar();
}

async function separar(id) {
  await pedir("/api/separar", { id });
  await refrescar();
  $("titulo").textContent += " · la separación se aplicará en el próximo análisis";
}

async function refrescar() {
  const guardada = seleccion;
  actual = await pedir(`/api/grupos/${actual.grupo}`);
  seleccion = guardada;
  pintar();
  await cargarLista();
}

/* Comparador: el segundo video sigue al primero a través de los tramos comunes. */

function relacionEntre(x, y) {
  const r = actual.relaciones.find((r) => (r.a === x && r.b === y) || (r.a === y && r.b === x));
  if (!r) return null;
  if (r.a === x) return r;
  const segmentos = r.segmentos.map((s) => ({ a0: s.b0, a1: s.b1, b0: s.a0, b1: s.a1 }));
  return { ...r, segmentos: segmentos.sort((p, q) => p.a0 - q.a0) };
}

function pareja() {
  const [x, y] = seleccion;
  if (seleccion.length >= 2) return [x, y];
  const principal = actual.archivos.find((a) => a.representante) ?? actual.archivos[0];
  const otro = x ?? actual.archivos.find((a) => a !== principal)?.id;
  return otro && otro !== principal.id ? [principal.id, otro] : null;
}

function comparar() {
  const ids = pareja();
  if (!ids) return;
  const relacion = relacionEntre(...ids);
  const medios = ids.map((id, i) => {
    const a = actual.archivos.find((x) => x.id === id);
    const esVideo = a.tipo === "video";
    const medio = crear(esVideo ? "video" : "img", { src: `/medio/${id}` });
    if (esVideo) Object.assign(medio, { muted: true, preload: "auto", playsInline: true });
    if (i === 1 && relacion?.espejo) medio.className = "espejo";
    medio.onerror = () => { $("nota").textContent = `El navegador no puede mostrar ${a.ruta}.`; };
    return { a, medio };
  });
  $("panes").replaceChildren(...medios.map(({ a, medio }) =>
    crear("figure", {}, medio, crear("figcaption", { textContent: `${a.ruta} · ${describir(a)}` }))));
  const videos = medios.map((m) => m.medio).filter((m) => m.tagName === "VIDEO");
  const segmentos = relacion?.segmentos ?? [];
  comparacion = videos.length === 2 ? { videos, segmentos } : null;
  $("reproducir").hidden = $("posicion").hidden = !comparacion;
  $("nota").textContent = !relacion ? "Emparentados a través de otra copia del grupo; sin sincronizar."
    : relacion.espejo ? "La copia está en espejo: aquí se muestra ya enderezada." : "";
  $("comparador").showModal();
  if (comparacion) irA(0);
}

const tramoTotal = () => comparacion.segmentos.reduce((suma, s) => suma + s.a1 - s.a0, 0);

function irA(fraccion) {
  const [a, b] = comparacion.videos;
  if (!comparacion.segmentos.length) {
    for (const v of [a, b]) v.currentTime = fraccion * (v.duration || 0);
    return;
  }
  let resto = fraccion * tramoTotal();
  for (const s of comparacion.segmentos) {
    if (resto <= s.a1 - s.a0) {
      a.currentTime = s.a0 + resto;
      b.currentTime = s.b0 + (resto * (s.b1 - s.b0)) / (s.a1 - s.a0);
      return;
    }
    resto -= s.a1 - s.a0;
  }
}

function seguir() {
  if (!comparacion || comparacion.videos[0].paused) return;
  const [a, b] = comparacion.videos;
  let recorrido = 0;
  for (const s of comparacion.segmentos) {
    if (a.currentTime <= s.a1) {
      if (a.currentTime < s.a0) a.currentTime = s.a0;
      const razon = (s.b1 - s.b0) / (s.a1 - s.a0);
      const debido = s.b0 + (a.currentTime - s.a0) * razon;
      b.playbackRate = Math.min(4, Math.max(0.25, razon));
      if (Math.abs(b.currentTime - debido) > 0.12) b.currentTime = debido;
      $("posicion").value = (1000 * (recorrido + a.currentTime - s.a0)) / tramoTotal();
      requestAnimationFrame(seguir);
      return;
    }
    recorrido += s.a1 - s.a0;
  }
  if (comparacion.segmentos.length) alternar();
}

function alternar() {
  if (!comparacion) return;
  const [a, b] = comparacion.videos;
  const parar = !a.paused;
  if (!parar && Number($("posicion").value) >= 995) irA(0);
  for (const v of [a, b]) parar ? v.pause() : v.play();
  $("reproducir").textContent = parar ? "Reproducir" : "Pausar";
  if (!parar) requestAnimationFrame(seguir);
}

$("reproducir").onclick = alternar;
$("posicion").oninput = (e) => irA(e.target.value / 1000);
$("cerrar").onclick = () => $("comparador").close();
$("comparador").onclose = () => {
  comparacion = null;
  $("panes").replaceChildren();
  $("reproducir").textContent = "Reproducir";
  $("posicion").value = 0;
};
$("filtro").onchange = cargarLista;

document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || /^(SELECT|INPUT)$/.test(e.target.tagName)) return;
  const tecla = e.key.toLowerCase();
  if ($("comparador").open) return;
  if (tecla === "j" || tecla === "k") {
    const lista = visibles();
    const indice = lista.findIndex((g) => g.grupo === actual?.grupo) + (tecla === "j" ? 1 : -1);
    if (lista[indice]) abrir(lista[indice].grupo);
  } else if (tecla === "v" && actual) {
    comparar();
  } else if (tecla in ESTADOS && seleccion.length) {
    decidir(seleccion, ESTADOS[tecla]);
  }
});

await cargarLista();
if (grupos.length) await abrir(visibles()[0].grupo);
