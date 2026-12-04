import {
  Alert,
  Button,
  Card,
  Group,
  Loader,
  SegmentedControl,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core';
import {
  IconAlertCircle,
  IconAlertTriangle,
  IconCircleCheck,
  IconDatabaseExport,
  IconDownload,
  IconTrash,
} from '@tabler/icons-react';
import { useCallback, useEffect, useState } from 'react';

import { usePeriodo } from '../../contexts/PeriodoContext';
import {
  descargarDatos,
  previsualizarVaciado,
  type ConjuntoDatos,
  type DatosSemestre,
} from '../../lib/datosSistemaApi';
import classes from './AdminCargaAlumnos.module.css';
import VaciarSemestreModal from './VaciarSemestreModal';

const CONJUNTOS: { id: ConjuntoDatos; nombre: string; detalle: string }[] = [
  {
    id: 'alumnos',
    nombre: 'Alumnos',
    detalle: 'Datos de registro: cuenta, folio, correos, ingeniería, escuela de procedencia, etc.',
  },
  {
    id: 'resultados',
    nombre: 'Resultados de exámenes',
    detalle: 'Cuestionarios, examen final, WebAssign y asistencia, una hoja por examen.',
  },
  {
    id: 'profesores',
    nombre: 'Profesores y grupos',
    detalle: 'Profesores, sus grupos y los alumnos de cada grupo.',
  },
  {
    id: 'usuarios',
    nombre: 'Usuarios',
    detalle: 'Administradores, acreditadores y profesores. Nunca incluye contraseñas.',
  },
  {
    id: 'configuracion',
    nombre: 'Configuración',
    detalle: 'Índice FI, ingenierías, materias, ligas y respuestas correctas.',
  },
];

function filasVaciado(d: DatosSemestre): [string, number][] {
  return [
    ['Alumnos y sus cuentas', d.alumnos],
    ['Resultados de cuestionarios', d.resultados.cuestionarios],
    ['Resultados del examen final', d.resultados.examen_final],
    ['Resultados de WebAssign', d.resultados.webassign],
    ['Resultados de asistencia', d.resultados.asistencia],
    ['Archivos de exámenes guardados', d.archivos],
    ['Filas de exámenes sin registrar', d.filas_no_registradas],
  ];
}

function mensaje(err: unknown, porDefecto: string): string {
  return err instanceof Error ? err.message : porDefecto;
}

function Descargas({ periodo }: { periodo: string }) {
  const [alcance, setAlcance] = useState<'semestre' | 'todos'>('semestre');
  const [descargando, setDescargando] = useState<ConjuntoDatos | null>(null);
  const [error, setError] = useState<string | null>(null);

  const descargar = async (conjunto: ConjuntoDatos) => {
    setDescargando(conjunto);
    setError(null);
    try {
      await descargarDatos(conjunto, alcance === 'semestre' ? periodo : undefined);
    } catch (err) {
      setError(mensaje(err, 'No se pudo descargar'));
    } finally {
      setDescargando(null);
    }
  };

  const boton = (conjunto: ConjuntoDatos) => ({
    leftSection: <IconDownload size={16} />,
    loading: descargando === conjunto,
    disabled: descargando !== null && descargando !== conjunto,
    onClick: () => void descargar(conjunto),
  });

  return (
    <Card withBorder p="xl" radius="lg">
      <Stack gap="md">
        <Group justify="space-between" align="flex-start" wrap="wrap">
          <div>
            <Group gap="sm">
              <IconDatabaseExport size={20} color="var(--mantine-color-indigo-6)" />
              <Title order={4}>Descargar datos</Title>
            </Group>
            <Text size="sm" c="dimmed" mt={4}>
              Elige de qué semestre y descarga cada tipo de dato en Excel, o todo en un ZIP.
            </Text>
          </div>
          <SegmentedControl
            value={alcance}
            onChange={(v) => setAlcance(v as 'semestre' | 'todos')}
            disabled={descargando !== null}
            data={[
              { value: 'semestre', label: `Solo ${periodo}` },
              { value: 'todos', label: 'Todos los semestres' },
            ]}
          />
        </Group>

        {error && (
          <Alert color="red" icon={<IconAlertCircle size={18} />} withCloseButton onClose={() => setError(null)}>
            {error}
          </Alert>
        )}

        <Table.ScrollContainer minWidth={520}>
          <Table verticalSpacing="sm">
            <Table.Tbody>
              <Table.Tr bg="indigo.0">
                <Table.Td>
                  <Text fw={700}>Todo</Text>
                  <Text size="sm" c="dimmed">
                    Todos los Excel de esta lista, el CREANI y los archivos de exámenes como se
                    subieron. Puede tardar hasta un minuto.
                  </Text>
                </Table.Td>
                <Table.Td ta="right">
                  <Button {...boton('todo')}>Descargar todo</Button>
                </Table.Td>
              </Table.Tr>
              {CONJUNTOS.map((c) => (
                <Table.Tr key={c.id}>
                  <Table.Td>
                    <Text fw={600}>{c.nombre}</Text>
                    <Text size="sm" c="dimmed">
                      {c.detalle}
                    </Text>
                  </Table.Td>
                  <Table.Td ta="right">
                    <Button
                      variant="light"
                      aria-label={`Descargar Excel de ${c.nombre}`}
                      {...boton(c.id)}
                    >
                      Excel
                    </Button>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Stack>
    </Card>
  );
}

function VaciarSemestre({ periodo }: { periodo: string }) {
  const [datos, setDatos] = useState<DatosSemestre | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [confirmando, setConfirmando] = useState(false);

  const cargar = useCallback(() => {
    let vigente = true;
    setDatos(null);
    setError(null);
    previsualizarVaciado(periodo)
      .then((d) => {
        if (vigente) setDatos(d);
      })
      .catch((err) => {
        if (vigente) setError(mensaje(err, 'No se pudo consultar el semestre'));
      });
    return () => {
      vigente = false;
    };
  }, [periodo]);

  useEffect(() => {
    setAviso(null);
    return cargar();
  }, [cargar]);

  const anteriores = Object.entries(datos?.resultados_anteriores ?? {});
  const vacio = datos !== null && filasVaciado(datos).every(([, n]) => n === 0);

  return (
    <Card withBorder p="xl" radius="lg" style={{ borderColor: 'var(--mantine-color-red-3)' }}>
      <Stack gap="md">
        <div>
          <Group gap="sm">
            <IconTrash size={20} color="var(--mantine-color-red-6)" />
            <Title order={4}>Vaciar datos del semestre {periodo}</Title>
          </Group>
          <Text size="sm" c="dimmed" mt={4}>
            Borra los alumnos que ingresaron en {periodo} y todos los datos de exámenes de ese semestre.
            No borra profesores, grupos, usuarios administrativos, configuración ni otros semestres. Para
            vaciar otro, cámbialo en el selector de arriba.
          </Text>
        </div>

        {aviso && (
          <Alert color="green" icon={<IconCircleCheck size={18} />}>
            {aviso}
          </Alert>
        )}
        {error && (
          <Alert color="red" icon={<IconAlertCircle size={18} />}>
            {error}
          </Alert>
        )}
        {!datos && !error && <Loader size="sm" />}

        {vacio && (
          <Text size="sm" c="dimmed">
            No hay alumnos ni exámenes que borrar en {periodo}.
          </Text>
        )}

        {datos && !vacio && (
          <>
            <Table verticalSpacing={6} maw={460}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Se borrará</Table.Th>
                  <Table.Th ta="right">Cantidad</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {filasVaciado(datos).map(([nombre, n]) => (
                  <Table.Tr key={nombre}>
                    <Table.Td>{nombre}</Table.Td>
                    <Table.Td ta="right">{n}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>

            {anteriores.length > 0 && (
              <Alert color="orange" variant="light" icon={<IconAlertTriangle size={18} />}>
                Estos alumnos también tienen resultados en semestres anteriores a su ingreso (
                {anteriores.map(([p, n]) => `${n} en ${p}`).join(', ')}), probablemente por un archivo
                subido en el semestre equivocado. Se borran junto con ellos.
              </Alert>
            )}
            {datos.alumnos_conservados > 0 && (
              <Alert color="blue" variant="light" icon={<IconAlertCircle size={18} />}>
                {datos.alumnos_conservados} alumnos que ingresaron en {periodo} no se borran porque tienen
                resultados o grupo en un semestre posterior. Solo pierden sus resultados de {periodo}.
              </Alert>
            )}

            <Button
              color="red"
              leftSection={<IconTrash size={18} />}
              onClick={() => setConfirmando(true)}
              style={{ alignSelf: 'flex-start' }}
            >
              Vaciar datos del semestre
            </Button>

            <VaciarSemestreModal
              opened={confirmando}
              datos={datos}
              onClose={() => setConfirmando(false)}
              onVaciado={(borrado) => {
                setConfirmando(false);
                setAviso(`Se vació ${borrado.periodo}: se borraron ${borrado.alumnos} alumnos y sus exámenes.`);
                cargar();
              }}
            />
          </>
        )}
      </Stack>
    </Card>
  );
}

export default function AdminDatos() {
  const { periodo } = usePeriodo();

  return (
    <>
      <div className={classes.welcome}>
        <Text component="h1" className={classes.welcomeTitle}>
          Datos del sistema · {periodo}
        </Text>
        <Text className={classes.welcomeSubtitle}>
          Descarga la información del sistema o vacía un semestre que ya terminó.
        </Text>
      </div>

      <Stack gap="lg" mt="lg">
        <Descargas periodo={periodo} />
        <VaciarSemestre periodo={periodo} />
      </Stack>
    </>
  );
}
