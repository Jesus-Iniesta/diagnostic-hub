import { Alert, Button, Group, List, Modal, Stack, Text, TextInput } from '@mantine/core';
import { IconAlertTriangle, IconDownload, IconTrash } from '@tabler/icons-react';
import { useEffect, useState } from 'react';

import { descargarDatos, vaciarSemestre, type DatosSemestre } from '../../lib/datosSistemaApi';

interface VaciarSemestreModalProps {
  opened: boolean;
  datos: DatosSemestre;
  onClose: () => void;
  onVaciado: (borrado: DatosSemestre) => void;
}

/** Confirmación del vaciado: ofrece el respaldo y pide escribir el semestre. */
export default function VaciarSemestreModal({ opened, datos, onClose, onVaciado }: VaciarSemestreModalProps) {
  const { periodo } = datos;
  const [confirmacion, setConfirmacion] = useState('');
  const [respaldando, setRespaldando] = useState(false);
  const [respaldado, setRespaldado] = useState(false);
  const [vaciando, setVaciando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!opened) return;
    setConfirmacion('');
    setRespaldado(false);
    setError(null);
  }, [opened, periodo]);

  const respaldar = async () => {
    setRespaldando(true);
    setError(null);
    try {
      await descargarDatos('todo', periodo);
      setRespaldado(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo descargar el respaldo');
    } finally {
      setRespaldando(false);
    }
  };

  const vaciar = async () => {
    setVaciando(true);
    setError(null);
    try {
      onVaciado(await vaciarSemestre(periodo, confirmacion.trim()));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo vaciar el semestre');
    } finally {
      setVaciando(false);
    }
  };

  const confirmado = confirmacion.trim().toUpperCase() === periodo;

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={<Text fw={700}>Vaciar datos del semestre {periodo}</Text>}
      centered
      closeOnClickOutside={false}
      withCloseButton={!vaciando}
      closeOnEscape={!vaciando}
    >
      <Stack gap="md">
        <Alert color="red" icon={<IconAlertTriangle size={18} />} title="Esta acción no se puede deshacer">
          <List size="sm" spacing={2}>
            <List.Item>
              Se borran {datos.alumnos} alumnos con su cuenta; ya no podrán entrar al sistema.
            </List.Item>
            <List.Item>Se borran los resultados y los archivos de exámenes de {periodo}.</List.Item>
          </List>
        </Alert>

        <div>
          <Text size="sm" mb={6}>
            Antes de continuar, descarga un respaldo. Incluye Excel y los archivos originales de los
            exámenes; sirve para consulta y no se restaura con un botón.
          </Text>
          <Button
            variant="light"
            leftSection={<IconDownload size={16} />}
            onClick={() => void respaldar()}
            loading={respaldando}
            disabled={vaciando}
          >
            {respaldado ? 'Respaldo descargado' : `Descargar respaldo de ${periodo}`}
          </Button>
        </div>

        <TextInput
          label={`Escribe ${periodo} para confirmar`}
          value={confirmacion}
          onChange={(e) => setConfirmacion(e.currentTarget.value)}
          disabled={vaciando}
          autoComplete="off"
        />

        {error && (
          <Alert color="red" variant="light">
            {error}
          </Alert>
        )}

        <Group justify="flex-end">
          <Button variant="default" onClick={onClose} disabled={vaciando}>
            Cancelar
          </Button>
          <Button
            color="red"
            leftSection={<IconTrash size={16} />}
            onClick={() => void vaciar()}
            loading={vaciando}
            disabled={!confirmado || respaldando}
          >
            Vaciar {periodo}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
