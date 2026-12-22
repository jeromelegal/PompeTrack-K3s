// SPDX-FileCopyrightText: Copyright Orangebot, Inc. and Medplum contributors
// SPDX-License-Identifier: Apache-2.0
import { notifications } from '@mantine/notifications';
import { normalizeErrorString } from '@medplum/core';
import { describe, expect, test, vi } from 'vitest';
import { showErrorNotification } from './notifications';

describe('notifications utils', () => {
  test('normalizes error and shows notification', () => {
    const showSpy = vi.spyOn(notifications, 'show').mockImplementation(() => 'id');
    const error = new Error('Original error');

    showErrorNotification(error);

    expect(showSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        color: 'red',
        title: 'Error',
        message: normalizeErrorString(error),
      })
    );

    showSpy.mockRestore();
  });
});
