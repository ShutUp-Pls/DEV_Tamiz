/* El circuito: todos los procesos de Tamiz en un diagrama, con lo que necesita cada uno y lo que le falta.

   El servidor dice qué piezas hay, cómo está cada una y de cuáles recibe algo. Aquí se colocan, se unen
   con cables y se ponen en marcha, una a una o todas las pendientes. Mientras algo trabaja la ventana no
   se cierra, porque la revisión de detrás está a punto de cambiar; se puede detener. */

import { $, crear, dibujo, intentar, pedir, pedirConAvance } from "./comun.js";

const ICONOS = {
  dato: "M8 1c3.6 0 6.2 1 6.2 2.5v9C14.2 14 11.6 15 8 15s-6.2-1-6.2-2.5v-9C1.8 2 4.4 1 8 1zm0 1.5c-2.8 0-4.5.6-4.7 1 .2.4 1.9 1 4.7 1s4.5-.6 4.7-1c-.2-.4-1.9-1-4.7-1zM3.3 5.4v2.4c.4.4 2 .9 4.7.9s4.3-.5 4.7-.9V5.4C11.600 5.800 9.900 6 8 6s-3.600-.2-4.700-.6zm0 4.200v2.700c.300.500 2 1.200 4.700 1.200s4.400-.7 4.700-1.200V9.600c-1.100.4-2.800.6-4.700.6s-3.600-.2-4.700-.6z",
  proceso: "M5 1h1.500v2h3V1H11v2h2v2h2v1.500h-2v3h2V11h-2v2h-2v2H9.500v-2h-3v2H5v-2H3v-2H1V9.500h2v-3H1V5h2V3h2zM4.500 4.500v7h7v-7zM6.300 6.300h3.400v3.400H6.300z",
  requisito: "M4.500 1H6v4h4V1h1.500v4H13v3.200A4.800 4.800 0 0 1 8.800 13v2H7.200v-2A4.800 4.800 0 0 1 3 8.200V5h1.500zm0 5.500v1.700a3.500 3.500 0 0 0 7 0V6.500z",
  destino: "M8 3c3.500 0 6 2.600 7.300 5-1.300 2.400-3.800 5-7.300 5S2 10.400.7 8C2 5.600 4.500 3 8 3zm0 1.500C5.500 4.500 3.600 6.200 2.400 8c1.200 1.800 3.100 3.500 5.600 3.500s4.400-1.700 5.600-3.500C12.400 6.200 10.500 4.500 8 4.500zm0 1a2.500 2.500 0 1 1 0 5 2.500 2.500 0 0 1 0-5z",
};
const CLASES = { dato: "Datos", proceso: "Proceso", requisito: "Requisito", destino: "Destino" };
/* El signo de cada estado: el color nunca va solo. */
const ESTADOS = {
  "al-dia": ["✓", "al día"], pendiente: ["!", "por ejecutar"], espera: ["…", "espera a otro"],
  opcional: ["○", "opcional"], apagado: ["–", "sin usar"], fallo: ["✕", "no se puede"],
};
/* Por dónde va cada cable: de qué lado sale, a cuál llega y, si dobla, por qué carril del hueco entre dos
   filas. Un lado es [cuál, a qué altura de él]. Los que no están aquí van rectos hacia la derecha. */
const RUTAS = {
  "ajustes>indexar": [["arriba", 0.5], ["abajo", 0.25], "alto"],
  "ajustes>buscar": [["arriba", 0.5], ["abajo", 0.25], "alto"],
  "ajustes>agrupar": [["arriba", 0.5], ["abajo", 0.25], "alto"],
  "ajustes>evaluar": [["arriba", 0.5], ["abajo", 0.25], "alto"],
  "indexar>significado": [["arriba", 0.5], ["abajo", 0.5]],
  "indexar>parecidos": [["abajo", 0.75], ["arriba", 0.75]],
  "ia>significado": [["izquierda", 0.5], ["derecha", 0.5]],
  "buscar>rescatar": [["arriba", 0.75], ["abajo", 0.25], "alto"],
  "rescatar>agrupar": [["abajo", 0.75], ["arriba", 0.75]],
  "revision>disco": [["arriba", 0.5], ["abajo", 0.5]],
  "revision>cambios": [["izquierda", null], ["arriba", 0.75], "bajo"],
  "cambios>cifras": [["abajo", 0.5], ["izquierda", 0.5]],
};
const CARRILES = { alto: 0.34, bajo: 0.7 };
const PUNTA = 6;

let estado = null;
let marcha = null; // Lo que está pasando ahora: { clave, texto, van, total, parte }.
let propia = false; // Si lo ha pedido esta página: entonces los avances llegan solos.
let mirada = null; // La pieza que se explica abajo.
let relevo = 0;
let sondeo = 0;
let acciones = {};

/* `alTerminar(primera)` pone al día la revisión, y dice si hasta ahora no había nada que revisar; `moverDisco()` lleva las carpetas al disco o las devuelve. */
export function iniciarCircuito(suyas) {
  acciones = suyas;
}

/* Vuelve a mirar cómo está todo. No hay que esperarla. */
export async function repasar() {
  relevo += 1;
  const turno = relevo;
  const nuevo = await pedir("/api/circuito");
  if (turno !== relevo) return;
  const vacio = estado?.vacio;
  estado = nuevo;
  const seguia = marcha !== null && !propia;
  if (!propia) marcha = estado.enMarcha;
  pintarBoton();
  if ($("circuito").open) pintar();
  // La página se recargó con algo en marcha: se sigue preguntando hasta que acabe.
  clearTimeout(sondeo);
  if (marcha && !propia) sondeo = setTimeout(() => intentar(repasar), 1000);
  else if (seguia) await acciones.alTerminar(vacio);
}

/* Al abrir Tamiz: si aún no hay nada que revisar, o algo sigue en marcha, se empieza por aquí. */
export async function abrirSiHaceFalta() {
  await repasar();
  if (estado.vacio || marcha) abrir();
}

function pintarBoton() {
  const n = estado.pendientes;
  $("abrir-circuito").classList.toggle("con-pendientes", n > 0);
  $("abrir-circuito").title = n ? `Circuito: ${procesos(n)} por ejecutar` : "Circuito: todo está al día";
}

const procesos = (n) => (n === 1 ? "1 proceso" : `${n} procesos`);

function abrir() {
  mirada = null;
  if (!$("circuito").open) $("circuito").showModal();
  pintar();
}

/* Poner en marcha */

function pasar(hasta) {
  return intentar(async () => {
    const vacio = estado.vacio;
    propia = true;
    marcha = { clave: hasta, texto: "Preparando", parte: null };
    pintar();
    let hecho = null;
    try {
      hecho = await pedirConAvance("/api/circuito", { hasta }, (paso) => {
        const otra = paso.clave !== marcha.clave;
        marcha = paso;
        // Al pasar a la siguiente, la anterior ya está al día.
        if (otra) intentar(repasar);
        pintarMarcha();
      });
    } finally {
      propia = false;
      marcha = null;
      // También si ha fallado: lo que se ve debe ser lo que hay.
      await acciones.alTerminar(vacio);
      await repasar();
    }
    contarLoHecho(hecho);
  });
}

function contarLoHecho({ hechos, avisos, detenido }) {
  const nombres = hechos.map((clave) => `«${pieza(clave).nombre}»`);
  const frase = detenido ? "Detenido. Lo que ya estaba hecho se conserva."
    : hechos.length ? `Hecho: ${new Intl.ListFormat("es").format(nombres)}.` : "Todo estaba al día.";
  const resto = avisos.length > 1 ? ` Y otros ${avisos.length - 1} avisos.` : "";
  $("circuito-resumen").textContent = avisos.length ? `${frase} ${avisos[0]}.${resto}` : frase;
}

const pieza = (clave) => estado.piezas.find((p) => p.clave === clave);

/* Dibujo */

function pintar() {
  if (!estado) return;
  const foco = document.activeElement?.closest?.(".pieza")?.dataset.clave;
  for (const p of estado.piezas) {
    const previa = $("placa").querySelector(`[data-clave="${p.clave}"]`);
    const nueva = tarjeta(p);
    if (previa) previa.replaceWith(nueva);
    else $("placa").append(nueva);
  }
  if (foco && !$("circuito").contains(document.activeElement)) {
    $("placa").querySelector(`[data-clave="${foco}"]`)?.focus();
  }
  $("circuito-resumen").textContent = estado.vacio && !estado.pendientes ? "No hay nada que analizar en esta carpeta."
    : estado.vacio ? "Aún no hay nada que revisar. Ejecuta los procesos de uno en uno, o todos seguidos."
    : estado.pendientes ? `${procesos(estado.pendientes)} por ejecutar.` : "Todo está al día.";
  explicar();
  tender();
  pintarMarcha();
}

function tarjeta(p) {
  const [signo, nombre] = ESTADOS[p.estado];
  const nodo = crear("div", { className: `pieza ${p.clase}`, tabIndex: 0, role: "group", ariaLabel: `${p.nombre}: ${nombre}` },
    crear("div", { className: "rotulo" }, dibujo(ICONOS[p.clase]), crear("h3", { textContent: p.nombre }),
      ...(p.palanca ? [palanca(p)] : [])),
    crear("p", { className: "estado" }, crear("b", { textContent: signo, title: nombre }), ` ${p.texto}`),
    crear("progress", { max: 1, hidden: true, ariaLabel: `Avance de ${p.nombre}` }), ...boton(p));
  nodo.dataset.clave = p.clave;
  nodo.dataset.estado = p.estado;
  nodo.onpointerenter = nodo.onfocusin = () => { mirada = p.clave; explicar(); };
  nodo.addEventListener("focusin", nodo.onfocusin);
  return nodo;
}

function boton(p) {
  if (p.clave === "revision") {
    return p.estado === "al-dia" ? [crear("button", { type: "button", textContent: "Revisar", onclick: cerrar })] : [];
  }
  if (!p.pasos && p.estado !== "opcional") return [];
  const texto = p.pasos > 1 ? `Ejecutar los ${p.pasos}` : p.estado === "opcional" ? "Adelantar"
    : p.hecha === null ? "Ejecutar" : "↻ Recargar";
  const titulo = p.pasos > 1 ? "Ejecuta antes los que le faltan y después este" : "";
  return [crear("button", { type: "button", textContent: texto, title: titulo, onclick: () => pasar(p.clave) })];
}

function palanca(p) {
  const nodo = crear("button", {
    type: "button", className: "palanca", role: "switch", ariaChecked: String(p.palanca.puesta),
    disabled: !p.palanca.disponible, ariaLabel: `Usar ${p.nombre}`,
    title: !p.palanca.disponible ? "Falta el extra de IA" : p.palanca.puesta ? "Dejar de usarlo" : "Usarlo",
    onclick: () => intentar(async () => {
      if (p.clave === "disco") return acciones.moverDisco();
      await pedir("/api/circuito/palanca", { pieza: p.clave, puesta: !p.palanca.puesta });
      return repasar();
    }),
  });
  return nodo;
}

/* Lo que cambia con cada avance, sin volver a pintar el resto. */
function pintarMarcha() {
  const trabajando = marcha !== null;
  $("circuito").toggleAttribute("data-trabajando", trabajando);
  $("circuito-todo").hidden = trabajando;
  $("circuito-todo").disabled = !estado?.pendientes;
  $("circuito-detener").hidden = !trabajando;
  $("circuito-cerrar").disabled = trabajando;
  $("circuito-cerrar").title = trabajando ? "Se puede cerrar cuando termine" : "Cerrar";
  if (!trabajando) $("circuito-detener").disabled = false;
  for (const nodo of $("placa").querySelectorAll(".pieza")) {
    const suya = trabajando && nodo.dataset.clave === marcha.clave;
    nodo.toggleAttribute("data-en-marcha", suya);
    const barra = nodo.querySelector("progress");
    barra.hidden = !suya;
    for (const b of nodo.querySelectorAll("button")) b.disabled = trabajando || (b.matches(".palanca") && !pieza(nodo.dataset.clave).palanca.disponible);
    if (!suya) continue;
    if (marcha.parte === null) barra.removeAttribute("value");
    else barra.value = marcha.parte;
    const cuenta = marcha.total ? ` · ${marcha.van} de ${marcha.total}` : marcha.van ? ` · ${marcha.van}` : "…";
    nodo.querySelector(".estado").textContent = `${marcha.texto}${cuenta}`;
  }
  for (const cable of $("cables").children) {
    cable.toggleAttribute("data-en-marcha", trabajando && cable.dataset.hacia === marcha.clave);
  }
  if (trabajando) $("circuito-resumen").textContent = marcha.clave ? `En marcha: ${pieza(marcha.clave)?.nombre}.` : "En marcha.";
}

function explicar() {
  const p = mirada && pieza(mirada);
  if (!p) {
    $("circuito-detalle").replaceChildren(crear("p", { className: "datos",
      textContent: "Pasa el ratón por una pieza para ver qué hace y por qué está así." }));
    return;
  }
  const cuando = p.hecha === null ? "" : `Última vez: ${momento(p.hecha)}, en ${duracion(p.segundos)}.`;
  $("circuito-detalle").replaceChildren(
    crear("h3", {}, p.nombre, crear("small", { textContent: ` ${CLASES[p.clase]} · ${ESTADOS[p.estado][1]}` })),
    crear("p", { textContent: p.descripcion }),
    ...(p.notas.length ? [crear("ul", {}, ...p.notas.map((n) => crear("li", { textContent: n })))] : []),
    ...(cuando ? [crear("p", { className: "datos", textContent: cuando })] : []),
  );
}

const momento = (segundos) => new Date(1000 * segundos).toLocaleString("es", { dateStyle: "medium", timeStyle: "short" });
const duracion = (s) => (s < 1 ? "menos de un segundo" : s < 90 ? `${Math.round(s)} s`
  : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);

/* Cables */

const caja = (clave) => {
  const nodo = $("placa").querySelector(`[data-clave="${clave}"]`);
  return { x: nodo.offsetLeft, y: nodo.offsetTop, ancho: nodo.offsetWidth, alto: nodo.offsetHeight };
};

function punto({ x, y, ancho, alto }, [lado, parte]) {
  if (lado === "arriba" || lado === "abajo") return [x + parte * ancho, lado === "arriba" ? y : y + alto];
  return [lado === "izquierda" ? x : x + ancho, y + parte * alto];
}

/* Solo en horizontal y vertical, como en un circuito. */
function recorrido(de, hacia) {
  const [a, b, ruta] = [caja(de), caja(hacia), RUTAS[`${de}>${hacia}`]];
  if (!ruta) {
    // La revisión es más alta que las demás: el cable llega a la altura de quien lo manda.
    const y = a.y + a.alto / 2;
    return [[a.x + a.ancho, y], [b.x, y]];
  }
  const [[ladoA, parteA], ladoB, carril] = ruta;
  const fin = punto(b, ladoB);
  if (!carril) {
    const inicio = punto(a, [ladoA, parteA]);
    const recto = inicio[0] === fin[0] || inicio[1] === fin[1];
    return recto ? [inicio, fin] : [inicio, [inicio[0], fin[1]], fin];
  }
  // El hueco es el que queda entre la fila de destino y la de al lado, hacia donde mira su borde.
  const hueco = parseFloat(getComputedStyle($("placa")).rowGap);
  const y = ladoB[0] === "abajo" ? fin[1] + hueco * CARRILES[carril] : fin[1] - hueco * (1 - CARRILES[carril]);
  if (parteA === null) return [[a.x, y], [fin[0], y], fin];
  const inicio = punto(a, [ladoA, parteA]);
  return [inicio, [inicio[0], y], [fin[0], y], fin];
}

function tender() {
  const cables = estado.piezas.flatMap((p) => p.entradas.map((de) => {
    const puntos = recorrido(de, p.clave);
    const [[x0, y0], [x, y]] = puntos.slice(-2);
    const [dx, dy] = [Math.sign(x - x0), Math.sign(y - y0)];
    const punta = `M${x} ${y}L${x - PUNTA * (dx || 1)} ${y - PUNTA * (dy || 1)}L${dx ? x - PUNTA * dx : x + PUNTA} ${dy ? y - PUNTA * dy : y + PUNTA}Z`;
    const grupo = document.createElementNS("http://www.w3.org/2000/svg", "g");
    for (const [clase, trazo] of [["hilo", `M${puntos.map((c) => c.join(" ")).join("L")}`], ["punta", punta]]) {
      const linea = document.createElementNS("http://www.w3.org/2000/svg", "path");
      linea.setAttribute("class", clase);
      linea.setAttribute("d", trazo);
      grupo.append(linea);
    }
    const origen = pieza(de).estado;
    grupo.dataset.hacia = p.clave;
    grupo.dataset.estado = [origen, p.estado].includes("apagado") ? "apagado" : origen === "al-dia" ? "vivo" : "espera";
    return grupo;
  }));
  // Los apagados, debajo: donde se juntan varios se ve el que lleva algo.
  cables.sort((a, b) => (b.dataset.estado === "apagado") - (a.dataset.estado === "apagado"));
  $("cables").replaceChildren(...cables);
}

function cerrar() {
  if (!marcha) $("circuito").close();
}

$("abrir-circuito").onclick = () => intentar(async () => {
  await repasar();
  abrir();
});
$("circuito-todo").onclick = () => pasar(null);
$("circuito-detener").onclick = () => intentar(async () => {
  $("circuito-detener").disabled = true;
  await pedir("/api/circuito/detener", {});
});
$("circuito-cerrar").onclick = cerrar;
/* Escape tampoco lo cierra con algo en marcha. */
$("circuito").addEventListener("cancel", (e) => { if (marcha) e.preventDefault(); });
$("circuito").addEventListener("keydown", (e) => { if (marcha && e.key === "Escape") e.preventDefault(); });
$("circuito-leyenda").append(...Object.values(ESTADOS).map(([signo, nombre]) => crear("span", {},
  crear("b", { textContent: signo }), ` ${nombre}`)));
new ResizeObserver(() => { if (estado && $("circuito").open) tender(); }).observe($("placa"));
