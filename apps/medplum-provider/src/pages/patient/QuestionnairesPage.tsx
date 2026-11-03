// SPDX-FileCopyrightText: Copyright Orangebot, Inc. and Medplum contributors
// SPDX-License-Identifier: Apache-2.0
import { Alert, Button, Group, Loader, Paper, Select, Stack, Text, Title } from '@mantine/core';
import { createReference, normalizeOperationOutcome } from '@medplum/core';
import type {
  DocumentReference,
  OperationOutcome,
  Patient,
  Questionnaire,
  QuestionnaireItem,
  QuestionnaireResponse,
  QuestionnaireResponseItem,
  QuestionnaireResponseItemAnswer,
} from '@medplum/fhirtypes';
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
  const [savedResponse, setSavedResponse] = useState<QuestionnaireResponse>();
  const [analysis, setAnalysis] = useState<string>();
  const [analysisModel, setAnalysisModel] = useState<string>();
  const [analyzing, setAnalyzing] = useState(false);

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
  const canAnalyze = Boolean(questionnaire && isNeedsQuestionnaire(questionnaire));

  const handleSubmit = useCallback(
    async (response: QuestionnaireResponse): Promise<void> => {
      if (!patientId || !questionnaire) {
        return;
      }
      setSaving(true);
      setOutcome(undefined);
      try {
        const patient: Patient = { resourceType: 'Patient', id: patientId };
        const createdResponse = await medplum.createResource({
          ...response,
          resourceType: 'QuestionnaireResponse',
          questionnaire: questionnaire.url ?? `Questionnaire/${questionnaire.id}`,
          status: 'completed',
          subject: createReference(patient),
          authored: new Date().toISOString(),
          source: author ? createReference(author) : undefined,
        });
        setSavedResponse(createdResponse);
        setAnalysis(undefined);
        setAnalysisModel(undefined);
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

  const handleAnalyze = useCallback(async (): Promise<void> => {
    if (!patientId || !questionnaire || !savedResponse?.id) {
      return;
    }
    setAnalyzing(true);
    setOutcome(undefined);
    try {
      const answerText = formatResponse(questionnaire.item, savedResponse.item);
      const apiResponse = await fetch('/api/mental-health/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          questions: [
            {
              question: questionnaire.title || questionnaire.name || 'Explorer ce dont tu as besoin',
              answer: answerText.slice(0, 12000),
            },
          ],
        }),
      });
      const result = (await apiResponse.json()) as { analysis?: string; model?: string; error?: string };
      if (!apiResponse.ok || !result.analysis?.trim()) {
        throw new Error(result.error || 'Le service d’analyse n’a pas renvoyé de résultat.');
      }

      const notice =
        'Analyse générée par IA à titre d’aide à la réflexion. Elle ne constitue pas un diagnostic médical et doit être évaluée par un professionnel.';
      const reportText = `${notice}\n\n${result.analysis.trim()}${result.model ? `\n\nModèle : ${result.model}` : ''}`;
      const patient: Patient = { resourceType: 'Patient', id: patientId };
      const report: DocumentReference = {
        resourceType: 'DocumentReference',
        status: 'current',
        type: { text: 'Analyse de santé mentale générée par IA' },
        category: [{ text: 'Analyse IA' }],
        subject: createReference(patient),
        author: author ? [createReference(author)] : undefined,
        date: new Date().toISOString(),
        description: notice,
        context: { related: [createReference(savedResponse)] },
        meta: {
          tag: [
            {
              system: 'https://phylcero.fr/fhir/CodeSystem/provider-document-tag',
              code: 'mental-health-ai-analysis',
            },
          ],
        },
        content: [
          {
            attachment: {
              contentType: 'text/plain; charset=utf-8',
              title: 'Analyse IA — Explorer ce dont tu as besoin',
              data: encodeText(reportText),
            },
          },
        ],
      };
      await medplum.createResource(report);
      setAnalysis(result.analysis.trim());
      setAnalysisModel(result.model);
    } catch (error) {
      setOutcome(normalizeOperationOutcome(error));
    } finally {
      setAnalyzing(false);
    }
  }, [author, medplum, patientId, questionnaire, savedResponse]);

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
                setSavedResponse(undefined);
                setAnalysis(undefined);
                setAnalysisModel(undefined);
              }}
              searchable
              clearable
            />
            {saved && (
              <Alert color="green" title="Réponse enregistrée">
                La réponse a été enregistrée dans le dossier du patient.
              </Alert>
            )}
            {saved && canAnalyze && (
              <Alert color="yellow" title="Aide à la réflexion par IA">
                Les réponses seront envoyées à Ollama sur le réseau local. Le texte généré sera enregistré comme
                DocumentReference lié à cette réponse et ne constitue pas un diagnostic médical.
                <Group mt="sm">
                  <Button onClick={() => void handleAnalyze()} loading={analyzing}>
                    {analysis ? 'Relancer l’analyse' : 'Analyser avec Ollama'}
                  </Button>
                </Group>
                {analysis && (
                  <Stack gap={4} mt="md">
                    {analysisModel && <Text size="xs" c="dimmed">Modèle : {analysisModel}</Text>}
                    <Text style={{ whiteSpace: 'pre-wrap' }}>{analysis}</Text>
                  </Stack>
                )}
              </Alert>
            )}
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

function isNeedsQuestionnaire(questionnaire: Questionnaire): boolean {
  const identifyingText = [questionnaire.title, questionnaire.name, questionnaire.url]
    .filter(Boolean)
    .join(' ')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLocaleLowerCase('fr');
  return identifyingText.includes('explorer ce dont tu as besoin');
}

function formatResponse(
  questions: QuestionnaireItem[] | undefined,
  answers: QuestionnaireResponseItem[] | undefined
): string {
  const questionTexts = new Map<string, string>();
  const indexQuestions = (items: QuestionnaireItem[] | undefined): void => {
    for (const item of items || []) {
      if (item.linkId) {
        questionTexts.set(item.linkId, item.text || item.linkId);
      }
      indexQuestions(item.item);
    }
  };
  indexQuestions(questions);

  const lines: string[] = [];
  const collectAnswers = (items: QuestionnaireResponseItem[] | undefined): void => {
    for (const item of items || []) {
      for (const answer of item.answer || []) {
        const value = answerValue(answer);
        if (value) {
          lines.push(`${questionTexts.get(item.linkId || '') || item.linkId || 'Réponse'} : ${value}`);
        }
      }
      collectAnswers(item.item);
    }
  };
  collectAnswers(answers);
  return lines.join('\n');
}

function answerValue(answer: QuestionnaireResponseItemAnswer): string {
  const valueEntry = Object.entries(answer).find(([key]) => key.startsWith('value'));
  if (!valueEntry) {
    return '';
  }
  const value = valueEntry[1];
  if (value === null || value === undefined) {
    return '';
  }
  if (typeof value === 'object') {
    const display = 'display' in value ? value.display : undefined;
    const text = 'text' in value ? value.text : undefined;
    const code = 'code' in value ? value.code : undefined;
    return String(display || text || code || JSON.stringify(value));
  }
  return String(value);
}

function encodeText(value: string): string {
  const bytes = new TextEncoder().encode(value);
  let binary = '';
  bytes.forEach((byte) => (binary += String.fromCharCode(byte)));
  return btoa(binary);
}
