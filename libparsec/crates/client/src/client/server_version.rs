// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use libparsec_client_connection::ConnectionError;
use libparsec_protocol::authenticated_cmds::latest::server_version::{Rep, Req};
use libparsec_types::anyhow;

#[derive(Debug, thiserror::Error)]
pub enum ClientServerVersionError {
    #[error("Cannot communicate with the server: {0}")]
    Offline(#[from] ConnectionError),
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

pub(super) async fn server_version(
    client: &super::Client,
) -> Result<String, ClientServerVersionError> {
    match client.cmds.send(Req).await? {
        Rep::Ok { version } => Ok(version),
        bad_rep @ Rep::UnknownStatus { .. } => {
            Err(anyhow::anyhow!("Unexpected server response: {bad_rep:?}").into())
        }
    }
}
