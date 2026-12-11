// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::{io::Write, path::PathBuf};

use libparsec::ClientConfig;

use crate::{
    testenv_utils::{
        DEFAULT_DEVICE_PASSWORD, get_testbed_server_addr, initialize_test_organization,
        new_environment,
    },
    ui::Color,
};

#[derive(clap::Parser)]
pub struct RunTestenv {
    /// Sourced script file
    #[arg(long, value_hint = clap::ValueHint::FilePath)]
    source_file: Option<PathBuf>,
    /// Skip initialization
    #[arg(short, long, default_value_t)]
    empty: bool,
    /// The organization ID to use for the test environment.
    #[arg(default_value_os = "Org", value_hint = clap::ValueHint::Other)]
    organization: libparsec::OrganizationID,
}

pub async fn run_testenv(ui: crate::Ui, run_testenv: RunTestenv) -> anyhow::Result<()> {
    let RunTestenv {
        source_file,
        empty,
        organization,
    } = run_testenv;

    let tmp_dir = std::env::temp_dir().join(format!("parsec-testenv-{}", uuid::Uuid::new_v4()));

    let url = get_testbed_server_addr();

    new_environment(&ui, &tmp_dir, source_file, url.clone()).await?;

    if !empty {
        let org = initialize_test_organization(ClientConfig::default(), url, organization).await?;

        ui.with_message(|fmt, out| {
            writeln!(
                out,
                "Alice & Bob devices (password: {}):",
                fmt.wrap_in_color(Color::Yellow, DEFAULT_DEVICE_PASSWORD)
            )?;
            writeln!(
                out,
                "- {} // Alice",
                fmt.wrap_in_color(Color::Yellow, &org.alice.device_id.hex()[..3])
            )?;
            writeln!(
                out,
                "- {} // Alice 2nd device",
                fmt.wrap_in_color(Color::Yellow, &org.other_alice.device_id.hex()[..3])
            )?;
            writeln!(
                out,
                "- {} // Bob",
                fmt.wrap_in_color(Color::Yellow, &org.bob.device_id.hex()[..3])
            )
        })?;
    }

    Ok(())
}
