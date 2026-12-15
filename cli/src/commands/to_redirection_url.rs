// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use libparsec::ParsecActionAddr;

use crate::ui::compat::SimpleDisplay;

#[derive(clap::Parser)]
pub struct Args {
    url: ParsecActionAddr,
}

pub async fn main(ui: crate::Ui, args: Args) -> anyhow::Result<()> {
    let Args { url } = args;
    log::trace!("To redirection URL, URL={url:?}");

    let redir_url: url::Url = match url {
        ParsecActionAddr::OrganizationBootstrap(addr) => addr.to_http_redirection_url(),
        ParsecActionAddr::WorkspacePath(addr) => addr.to_http_redirection_url(),
        ParsecActionAddr::Invitation(addr) => addr.to_http_redirection_url(),
        ParsecActionAddr::PkiEnrollment(addr) => addr.to_http_redirection_url(),
        ParsecActionAddr::AsyncEnrollment(addr) => addr.to_http_redirection_url(),
        ParsecActionAddr::TOTPReset(addr) => addr.to_http_redirection_url(),
    };
    ui.data_print(&SimpleDisplay(redir_url))?;
    Ok(())
}
