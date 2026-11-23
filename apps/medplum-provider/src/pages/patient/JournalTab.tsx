// SPDX-FileCopyrightText: Copyright Orangebot, Inc. and Medplum contributors
// SPDX-License-Identifier: Apache-2.0
import { Alert, Button, Card, Group, Loader, Stack, Text, TextInput, Textarea, Title } from '@mantine/core';
import { createReference, formatDate, normalizeOperationOutcome } from '@medplum/core';
import type { DocumentReference, OperationOutcome, Patient } from '@medplum/fhirtypes';
import { Document, OperationOutcomeAlert, useMedplum, useMedplumProfile } from '@medplum/react';
import type { JSX } from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'react-router';
import { showErrorNotification } from '../../utils/notifications';

const JOURNAL_TAG_SYSTEM = 'https://phylcero.fr/fhir/CodeSystem/provider-document-tag';
const JOURNAL_TAG = 'personal-journal';
const JOURNAL_CATEGORY_SYSTEM = 'https://phylcero.fr/fhir/CodeSystem/document-category';
const JOURNAL_CATEGORY = 'personal-journal';

export function JournalTab(): JSX.Element {
  const medplum = useMedplum();
  const author = useMedplumProfile();
  const { patientId } = useParams();
  const [entries, setEntries] = useState<DocumentReference[]>([]);
  const [selectedId, setSelectedId] = useState<string>();
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [outcome, setOutcome] = useState<OperationOutcome>();

  const selectedEntry = useMemo(() => entries.find((entry) => entry.id === selectedId), [entries, selectedId]);

  const loadEntries = useCallback(async (): Promise<void> => {
    if (!patientId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setOutcome(undefined);
    try {
      const documents = await medplum.searchResources(
        'DocumentReference',
        { subject: `Patient/${patientId}`, _count: '100', _sort: '-date' },
        { cache: 'no-cache' }
      );
      const journalEntries = documents.filter((doc) =>
        doc.meta?.tag?.some((tag) => tag.system === JOURNAL_TAG_SYSTEM && tag.code === JOURNAL_TAG)
      );
      setEntries(journalEntries);
    } catch (error) {
      setOutcome(normalizeOperationOutcome(error));
    } finally {
      setLoading(false);
    }
  }, [medplum, patientId]);

  useEffect(() => {
    loadEntries().catch(showErrorNotification);
  }, [loadEntries]);

  const startNewEntry = (): void => {
    setSelectedId(undefined);
    setTitle('');
    setBody('');
    setOutcome(undefined);
  };

  const openEntry = (entry: DocumentReference): void => {
    setSelectedId(entry.id);
    setTitle(entry.content?.[0]?.attachment?.title || '');
    setBody(decodeText(entry.content?.[0]?.attachment?.data || ''));
    setOutcome(undefined);
  };

  const saveEntry = async (): Promise<void> => {
    if (!patientId || !title.trim() || !body.trim()) {
      return;
    }
    setSaving(true);
    setOutcome(undefined);
    try {
      const patient: Patient = { resourceType: 'Patient', id: patientId };
      const now = new Date().toISOString();
      const resource: DocumentReference = {
        ...(selectedEntry || {}),
        resourceType: 'DocumentReference',
        status: 'current',
        type: { text: 'Journal intime' },
        category: [
          {
            coding: [{ system: JOURNAL_CATEGORY_SYSTEM, code: JOURNAL_CATEGORY, display: 'Journal intime' }],
            text: 'Journal intime',
          },
        ],
        subject: createReference(patient),
        author: author ? [createReference(author)] : undefined,
        date: selectedEntry?.date || now,
        meta: {
          ...selectedEntry?.meta,
          tag: [
            ...(selectedEntry?.meta?.tag || []).filter(
              (tag) => !(tag.system === JOURNAL_TAG_SYSTEM && tag.code === JOURNAL_TAG)
            ),
            { system: JOURNAL_TAG_SYSTEM, code: JOURNAL_TAG, display: 'Page de journal intime' },
          ],
        },
        content: [
          {
            attachment: {
              contentType: 'text/plain; charset=utf-8',
              title: title.trim(),
              data: encodeText(body),
            },
          },
        ],
      };

      const saved = selectedEntry?.id ? await medplum.updateResource(resource) : await medplum.createResource(resource);
      setEntries((current) => [saved, ...current.filter((entry) => entry.id !== saved.id)]);
      setSelectedId(saved.id);
      setTitle(saved.content?.[0]?.attachment?.title || title.trim());
      setBody(decodeText(saved.content?.[0]?.attachment?.data || encodeText(body)));
    } catch (error) {
      setOutcome(normalizeOperationOutcome(error));
      showErrorNotification(error);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Document>
      <Stack gap="md">
        <Group justify="space-between" align="flex-start">
          <div>
            <Title order={2}>Journal intime</Title>
            <Text c="dimmed">Pages privées du dossier de ce patient, enregistrées dans Medplum.</Text>
          </div>
          <Button onClick={startNewEntry}>Nouvelle page</Button>
        </Group>

        {outcome && <OperationOutcomeAlert outcome={outcome} />}
        <Alert color="yellow" title="Confidentialité">
          Les pages sont enregistrées dans le dossier patient Medplum et suivent les accès de ce dossier.
        </Alert>

        {loading ? (
          <Loader />
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(220px, 1fr) minmax(0, 2fr)', gap: 16 }}>
            <Stack gap="xs">
              {entries.length === 0 ? (
                <Text c="dimmed">Aucune page de journal pour ce patient.</Text>
              ) : (
                entries.map((entry) => (
                  <Card
                    key={entry.id}
                    withBorder
                    padding="sm"
                    onClick={() => openEntry(entry)}
                    style={{
                      cursor: 'pointer',
                      borderColor: selectedId === entry.id ? 'var(--mantine-primary-color-filled)' : undefined,
                    }}
                  >
                    <Text fw={600}>{entry.content?.[0]?.attachment?.title || 'Page sans titre'}</Text>
                    <Text size="xs" c="dimmed">
                      {entry.date ? formatDate(entry.date) : 'Date inconnue'}
                    </Text>
                  </Card>
                ))
              )}
            </Stack>

            <Card withBorder>
              {selectedId && !selectedEntry ? (
                <Text c="dimmed">Cette page n’est plus disponible. Actualisez la liste.</Text>
              ) : (
                <Stack>
                  <TextInput
                    label="Titre"
                    value={title}
                    onChange={(event) => setTitle(event.currentTarget.value)}
                    maxLength={200}
                  />
                  <Textarea
                    label="Texte"
                    value={body}
                    onChange={(event) => setBody(event.currentTarget.value)}
                    minRows={12}
                    autosize
                    maxRows={30}
                    maxLength={50000}
                  />
                  <Group justify="flex-end">
                    <Button onClick={() => void saveEntry()} loading={saving} disabled={!title.trim() || !body.trim()}>
                      Enregistrer
                    </Button>
                  </Group>
                </Stack>
              )}
            </Card>
          </div>
        )}
      </Stack>
    </Document>
  );
}

function encodeText(value: string): string {
  const bytes = new TextEncoder().encode(value);
  let binary = '';
  bytes.forEach((byte) => (binary += String.fromCharCode(byte)));
  return btoa(binary);
}

function decodeText(value: string): string {
  const binary = atob(value);
  const bytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}
