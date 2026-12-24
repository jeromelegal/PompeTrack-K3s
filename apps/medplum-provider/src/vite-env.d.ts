// SPDX-FileCopyrightText: Copyright Orangebot, Inc. and Medplum contributors
// SPDX-License-Identifier: Apache-2.0
/// <reference types="vite/client" />
interface Window {
  config: {
    MEDPLUM_LOGO_URL: string;
  };
  __APP_CONFIG__: {
    MEDPLUM_BASE_URL: string;
    MEDPLUM_CLIENT_ID: string;
  };
}
