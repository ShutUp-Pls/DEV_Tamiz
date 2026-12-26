/* Los videos de la página. Primero se intenta el archivo tal cual; si el navegador no sabe leerlo, el
   servidor lo convierte por trozos con ffmpeg y aquí se van encadenando.

   Al resto del código le da igual cuál de los dos sea: es un <video> en el que se puede saltar. */

const ADELANTO = 2;
const LEJOS = 8;

/* El navegador abre seis conexiones por nombre de servidor, y un video que ya tiene bastante
   retiene la suya varios segundos. Por eso los videos van por el otro nombre de este mismo
   equipo: así nunca hacen esperar a las decisiones ni a las miniaturas. */
const OTRO_NOMBRE = `http://${location.hostname === "localhost" ? "127.0.0.1" : "localhost"}:${location.port}`;

/* Cómo dejar de atender a cada video. */
const cierres = new WeakMap();

/* `alConvertir(codec)` avisa de que lo que se ve ya no es el archivo original. */
export function crearVideo(id, alFallar, alConvertir = () => {}) {
  const video = document.createElement("video");
  Object.assign(video, { muted: true, preload: "auto", playsInline: true });
  const ruta = `/medio/${id}`;
  let instante = 0;
  const convertir = () => {
    video.onerror = video.onloadedmetadata = null;
    encadenar(video, id, instante, alConvertir).catch(() => {
      if (cierres.has(video)) alFallar();
    });
  };
  video.onerror = () => {
    // Si ya se estaba viendo, el otro nombre funciona: lo que falla es el contenido.
    if (video.error.code === MediaError.MEDIA_ERR_DECODE) {
      instante = video.currentTime;
      convertir();
      return;
    }
    video.onerror = convertir;
    video.src = ruta;
  };
  // Si entiende el sonido pero no la imagen, el navegador no da ningún error: se queda en negro.
  video.onloadedmetadata = () => { if (!video.videoWidth) convertir(); };
  cierres.set(video, () => {});
  video.src = OTRO_NOMBRE + ruta;
  return video;
}

export function soltarVideo(video) {
  // Sin esto el navegador sigue descargando y retiene la conexión.
  video.onerror = video.onloadedmetadata = null;
  cierres.get(video)?.();
  cierres.delete(video);
  video.pause();
  video.removeAttribute("src");
  video.load();
}

const ocurre = (nodo, suceso) => new Promise((listo) => { nodo.addEventListener(suceso, listo, { once: true }); });

async function encadenar(video, id, instante, alConvertir) {
  const respuesta = await fetch(`/api/archivos/${id}/conversion`);
  if (!respuesta.ok) throw new Error(respuesta.status);
  const { duracion, paso, tipo, codec } = await respuesta.json();
  if (!cierres.has(video)) return; // Se soltó mientras tanto.
  const medio = new MediaSource();
  const direccion = URL.createObjectURL(medio);
  let vivo = true;
  let peticion = null;
  let despertar = () => {};
  cierres.set(video, () => {
    vivo = false;
    peticion?.abort();
    despertar();
    URL.revokeObjectURL(direccion);
  });
  const abierto = ocurre(medio, "sourceopen");
  video.src = direccion;
  await abierto;
  if (!vivo) return;
  alConvertir(codec);
  medio.duration = duracion;
  const cola = medio.addSourceBuffer(tipo);
  if (instante) video.currentTime = instante;

  let ultimo = Math.max(0, Math.ceil(duracion / paso - 0.001) - 1);
  const puestos = new Set();
  const enCurso = () => Math.min(ultimo, Math.floor(video.currentTime / paso));
  const siguiente = () => {
    for (let n = enCurso(); n <= Math.min(ultimo, enCurso() + ADELANTO); n += 1) if (!puestos.has(n)) return n;
    return null;
  };
  let pidiendo = null;
  const revisar = () => {
    // Al saltar lejos, lo que se estaba pidiendo ya no corre prisa.
    if (pidiendo !== null && siguiente() !== null && Math.abs(pidiendo - enCurso()) > ADELANTO) peticion.abort();
    despertar();
  };
  video.addEventListener("seeking", revisar);
  video.addEventListener("timeupdate", revisar);

  while (vivo) {
    const n = siguiente();
    if (n === null) {
      await new Promise((listo) => { despertar = listo; });
      continue;
    }
    peticion = new AbortController();
    pidiendo = n;
    let trozo;
    try {
      const llegada = await fetch(`${OTRO_NOMBRE}/trozo/${id}/${n}`, { signal: peticion.signal })
        .catch((error) => {
          if (error.name === "AbortError") throw error;
          return fetch(`/trozo/${id}/${n}`, { signal: peticion.signal });
        });
      if (!llegada.ok) throw new Error(llegada.status);
      trozo = llegada.status === 204 ? null : await llegada.arrayBuffer();
    } catch (error) {
      if (error.name === "AbortError") continue;
      throw error;
    } finally {
      pidiendo = null;
    }
    if (!vivo) return;
    if (!trozo) {
      // Dura algo menos de lo que declaraba.
      if (n === 0) throw new Error("vacío");
      ultimo = n - 1;
    } else {
      cola.timestampOffset = n * paso;
      cola.appendBuffer(trozo);
      await ocurre(cola, "updateend");
      puestos.add(n);
    }
    for (const lejano of [...puestos].filter((x) => Math.abs(x - enCurso()) > LEJOS)) {
      if (!vivo) return;
      if (medio.readyState !== "open") break;
      cola.remove(lejano * paso, (lejano + 1) * paso);
      await ocurre(cola, "updateend");
      puestos.delete(lejano);
    }
    // Sin decirle que ahí acaba, esperaría más y nunca se daría por terminado.
    if (vivo && puestos.has(ultimo) && medio.readyState === "open") medio.endOfStream();
  }
}
