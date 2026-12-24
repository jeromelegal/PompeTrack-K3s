// SPDX-FileCopyrightText: Copyright Orangebot, Inc. and Medplum contributors
// SPDX-License-Identifier: Apache-2.0
import { MantineProvider } from '@mantine/core';
import { Notifications } from '@mantine/notifications';
import { HomerSimpson, MockClient } from '@medplum/mock';
import * as medplumReact from '@medplum/react';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { ExportTab } from './ExportTab';

vi.mock('@medplum/react', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@medplum/react')>();
  return {
    ...actual,
    PatientExportForm: ({ patient }: { patient: { reference?: string } }) => (
      <div data-testid="patient-export-form">{patient.reference}</div>
    ),
  };
});

describe('ExportTab', () => {
  let medplum: MockClient;

  beforeEach(async () => {
    medplum = new MockClient();
    vi.clearAllMocks();
  });

  const setup = (url: string): ReturnType<typeof render> => {
    return render(
      <MemoryRouter initialEntries={[url]}>
        <medplumReact.MedplumProvider medplum={medplum}>
          <MantineProvider>
            <Notifications />
            <Routes>
              <Route path="/Patient/:patientId/export" element={<ExportTab />} />
            </Routes>
          </MantineProvider>
        </medplumReact.MedplumProvider>
      </MemoryRouter>
    );
  };

  test('Renders PatientExportForm', () => {
    setup(`/Patient/${HomerSimpson.id}/export`);
    expect(screen.getByTestId('patient-export-form')).toBeInTheDocument();
  });

  test('Passes correct patient reference to PatientExportForm', () => {
    setup(`/Patient/${HomerSimpson.id}/export`);
    expect(screen.getByTestId('patient-export-form')).toHaveTextContent(`Patient/${HomerSimpson.id}`);
  });
});
