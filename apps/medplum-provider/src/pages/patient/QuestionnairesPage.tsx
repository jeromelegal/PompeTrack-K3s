// SPDX-FileCopyrightText: Copyright Orangebot, Inc. and Medplum contributors
// SPDX-License-Identifier: Apache-2.0
import { Alert, Button, Group, Loader, Paper, Select, Stack, Text, Title } from '@mantine/core';
import { createReference, normalizeOperationOutcome } from '@medplum/core';
import type { OperationOutcome, Patient, Questionnaire, QuestionnaireResponse } from '@medplum/fhirtypes';
import { Document, OperationOutcomeAlert, QuestionnaireForm, useMedplum, useMedplumProfile } from '@medplum/react';
import type { JSX } from 'react';
import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'react-router';
import { showErrorNotification } from '../../utils/notifications';

export function QuestionnairesPage(): JSX.Element {
  const medplum = useMedplum();
  const author = useMedplumProfile();
  const { patientId } = useParams();
  const [questionnaires, setQuestionnaires] = useState<Questionnaire[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [outcome, setOutcome] = useState<OperationOutcome>();
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let active = true;
    medplum
      .searchResources('Questionnaire', { status: 'active', _count: '100', _sort: 'title' }, { cache: 'no-cache' })
      .then((results) => {
        if (active) {
          setQuestionnaires(results);
        }
      })
      .catch((error) => {
        if (active) {
          setOutcome(normalizeOperationOutcome(error));
        }
      })
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [medplum]);

  const questionnaire = questionnaires.find((item) => item.id === selectedId);

  const handleSubmit = useCallback(
    async (response: QuestionnaireResponse): Promise<void> => {
      if (!patientId || !questionnaire) {
        return;
      }
      setSaving(true);
      setOutcome(undefined);
      try {
        const patient: Patient = { resourceType: 'Patient', id: patientId };
        await medplum.createResource({
          ...response,
          resourceType: 'QuestionnaireResponse',
          questionnaire: questionnaire.url ?? `Questionnaire/${questionnaire.id}`,
          status: 'completed',
          subject: createReference(patient),
          authored: new Date().toISOString(),
          source: author ? createReference(author) : undefined,
        });
        setSaved(true);
      } catch (error) {
        setOutcome(normalizeOperationOutcome(error));
        showErrorNotification(error);
      } finally {
        setSaving(false);
      }
    },
    [author, medplum, patientId, questionnaire]
  );

  return (
    <Document>
      <Stack gap="md">
        <div>
          <Title order={2}>Questionnaires</Title>
          <Text c="dimmed">Choisissez un questionnaire actif dans Medplum et remplissez-le pour ce patient.</Text>
        </div>
        {outcome && <OperationOutcomeAlert outcome={outcome} />}
        {loading ? (
          <Loader />
        ) : questionnaires.length === 0 ? (
          <Alert title="Aucun questionnaire actif" color="blue">
            Aucun Questionnaire actif n’a été trouvé dans le projet Medplum connecté.
          </Alert>
        ) : (
          <>
            <Select
              label="Questionnaire"
              placeholder="Sélectionner un questionnaire"
              data={questionnaires
                .filter((item): item is Questionnaire & { id: string } => Boolean(item.id))
                .map((item) => ({ value: item.id, label: item.title || item.name || item.id }))}
              value={selectedId}
              onChange={(value) => {
                setSelectedId(value);
                setSaved(false);
              }}
              searchable
              clearable
            />
            {saved && <Alert color="green" title="Réponse enregistrée">La réponse a été enregistrée dans le dossier du patient.</Alert>}
            {questionnaire && (
              <Paper withBorder p="md">
                <QuestionnaireForm key={questionnaire.id} questionnaire={questionnaire} onSubmit={handleSubmit} />
                {saving && <Group justify="center" mt="md"><Loader size="sm" /></Group>}
              </Paper>
            )}
          </>
        )}
      </Stack>
    </Document>
  );
}
