// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::io::Write;

use anyhow::Context;
use dialoguer::Confirm;
use libparsec::{ParsecAddr, Url};

use crate::{
    ui::{Color, compat::AvailableDeviceDisplay},
    utils::*,
};

crate::clap_parser_with_shared_opts_builder!(
    #[with = config_dir, device, force]
    pub struct Args {
        /// The new server URL
        #[arg(short, long, value_hint = clap::ValueHint::Url)]
        server_url: Url,
    }
);

pub async fn main(ui: crate::Ui, args: Args) -> anyhow::Result<()> {
    let Args {
        config_dir,
        device: device_short_id,
        server_url,
        force,
    } = args;
    let device = load_device_file(&config_dir, device_short_id.clone()).await?;

    let server_url = ParsecAddr::from_http_url(server_url.as_str())
        .or_else(|_| server_url.as_str().parse())
        .context("Invalid provided URL")?;

    let device = AvailableDeviceDisplay(device);

    ui.with_message(|_, out| write!(out, "You are about to update the following device:"))?;
    ui.message_println(&device)?;
    ui.with_message(|fmt, out| {
        writeln!(
            out,
            "Current server URL: {url}",
            url = fmt.wrap_in_color(Color::Yellow, &device.server_addr)
        )
    })?;
    ui.with_message(|fmt, out| {
        writeln!(
            out,
            "New server URL: {url}",
            url = fmt.wrap_in_color(Color::Yellow, &server_url)
        )
    })?;

    if force || Confirm::new().with_prompt("Are you sure? ").interact()? {
        let access_strategy = crate::utils::get_access_strategy_for_device(
            &config_dir,
            device_short_id,
            Some(server_url.clone()),
        )
        .await?;

        libparsec_platform_device_loader::update_device_overwrite_server_addr(
            &config_dir,
            &access_strategy,
            server_url.clone(),
        )
        .await?;

        ui.with_message(|_, out| write!(out, "Device updated successfully"))?;
    } else {
        ui.with_message(|_, out| writeln!(out, "Operation cancelled"))?;
    }

    Ok(())
}
