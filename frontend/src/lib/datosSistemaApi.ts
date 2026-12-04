import { API_BASE_URL } from '../config';
import { ApiError, apiFetch } from './api';

const URL_BASE = `${API_BASE_URL}/admin/datos`;

/** Conjuntos que se pueden descargar; "todo" es un ZIP con todos. */
export type ConjuntoDatos =
  | 'todo'
  | 'alumnos'
  | 'resultados'
  | 'profesores'
  | 'usuarios'
  | 'configuracion';

/** Lo que se borra (o se borró) al vaciar un semestre. */
export interface DatosSemestre {
  periodo: string;
  alumnos: number;
  /** Ingresaron en el semestre pero tienen datos en uno posterior: no se borran. */
  alumnos_conservados: number;
  resultados: {
    cuestionarios: number;
    examen_final: number;
    webassign: number;
    asistencia: number;
  };
  /** Resultados de esos alumnos guardados en semestres anteriores: {semestre: cuántos}. */
  resultados_anteriores: Record<string, number>;
  archivos: number;
  filas_no_registradas: number;
}

/** Descarga un conjunto; sin `periodo`, de todos los semestres. */
export async function descargarDatos(conjunto: ConjuntoDatos, periodo?: string): Promise<void> {
  const qs = periodo ? `?periodo=${encodeURIComponent(periodo)}` : '';
  const res = await fetch(`${URL_BASE}/exportar/${conjunto}${qs}`, { credentials: 'include' });
  if (!res.ok) {
    throw new ApiError(`No se pudo generar la descarga (error ${res.status})`, res.status);
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = `${conjunto === 'todo' ? 'tutonet' : conjunto}_${periodo ?? 'todos'}.${conjunto === 'todo' ? 'zip' : 'xlsx'}`;
  a.click();
  URL.revokeObjectURL(url);
}

export function previsualizarVaciado(periodo: string): Promise<DatosSemestre> {
  return apiFetch<DatosSemestre>(`${URL_BASE}/semestre?periodo=${encodeURIComponent(periodo)}`);
}

/** Borra los alumnos y los exámenes del semestre. No se puede deshacer. */
export function vaciarSemestre(periodo: string, confirmacion: string): Promise<DatosSemestre> {
  return apiFetch<DatosSemestre>(`${URL_BASE}/semestre/vaciar`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ periodo, confirmacion }),
  });
}
