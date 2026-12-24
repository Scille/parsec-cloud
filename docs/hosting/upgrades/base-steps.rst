.. Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

.. _doc_hosting_migration_base_steps:
.. _doc_hosting_maintenance_upgrade:
.. _doc_hosting_maintenance_upgrade_docker:
.. _doc_hosting_maintenance_upgrade_linux:

.. cspell:words linenos

========================
Server Migration: Basics
========================

This section describes the base steps common to any Parsec Server upgrade or downgrade.

Each version-specific migration guide (e.g. :ref:`Migration 3.10 → 3.11 <doc_hosting_migration_310_to_311>`)
covers breaking changes for that release and refers back to this page for the standard workflow.

.. important::

  The steps below assume that you deployed Parsec following the instructions from the
  :ref:`Server deployment section <doc_hosting_deployment>`. If you deployed
  Parsec differently, you might need to adapt them to your custom deployment.

1. Back up the data
===================

Before changing server versions, back up both the database and object storage in case you need to roll back:

- :ref:`Backing up the database <doc_hosting_maintenance_backup_database>`
- :ref:`Backing up the storage <doc_hosting_maintenance_backup_storage>`

.. note::

  Back up the PostgreSQL database **before** the Object Storage to ensure data consistency
  (see :ref:`Notes on data consistency <doc_hosting_maintenance_backup_restore>`).

2. Upgrade Parsec Server
========================

Follow the instructions matching your deployment method:

.. _doc_hosting_migration_base_steps_docker:

Docker
------

#. Update the ``parsec`` Docker image tag in ``parsec-server.docker.yaml`` from ``<OLD_VERSION>``
   to ``<NEW_VERSION>`` (this tag is used by both the migration and server services):

   .. code-block:: yaml
     :linenos:
     :emphasize-lines: 4

     services:
       # ...
       parsec:
         image: ghcr.io/scille/parsec-cloud/parsec-server:<NEW_VERSION>
         # ...

#. Apply database migrations and restart the stack:

   - **Standard stack (v3.10+):** Migrations run automatically on startup via the dedicated
     ``pre-parsec`` one-shot service. Recreate the stack:

     .. code-block:: bash

       docker compose --file parsec-server.docker.yaml down
       docker compose --file parsec-server.docker.yaml up --detach

   - **Custom or legacy stack (pre-v3.10):** Stop server, inspect pending migrations with ``--dry-run``
     and apply them manually:

     .. code-block:: bash

       docker compose --file parsec-server.docker.yaml down
       docker compose --file parsec-server.docker.yaml run --rm parsec migrate --dry-run
       docker compose --file parsec-server.docker.yaml run --rm parsec migrate

.. _restart_parsec_server_container:

     Then restart the server container:

     .. code-block:: bash

       docker compose --file parsec-server.docker.yaml restart parsec

.. _doc_hosting_migration_base_steps_linux:

Linux (direct installation)
---------------------------

.. important::

  If you customized email templates or server pages (see :ref:`Parsec customizations <doc_hosting_custom_branding>`),
  ensure they are stored *outside* the installation directory and loaded via ``--template-dir``
  so they are not overwritten during installation.

#. Stop the running Parsec Server service (for example, with :command:`systemctl`):

   .. code-block:: bash

     systemctl stop parsec.service

#. Verify the :ref:`base requirements <doc_hosting_deployment_prerequisites>` and
   :ref:`Linux deployment requirements <doc_hosting_deployment_with_linux>`,
   then install the new version:

   .. code-block:: bash

     python -m pip install \
       --require-virtualenv \
       --requirement python-linux-requirements.txt

   .. note::

     The requirements file can be found here:
     `python-linux-requirements.txt <https://github.com/Scille/parsec-cloud/releases/download/v3.11.1-a.0.dev.20811+ca74f75/python-linux-requirements.txt>`_

#. Verify the installed version:

   .. code-block:: bash

     python -m parsec --version

#. Inspect and apply database migrations:

   .. code-block:: bash

     python -m parsec migrate --dry-run
     python -m parsec migrate

   .. note::

     In ``--dry-run`` output, lines ending with ``already applied`` are already present in the
     database, whereas lines ending with ``✔`` will be applied.

#. Restart the Parsec Server service:

   .. code-block:: bash

     systemctl restart parsec.service

3. Verify the deployment
========================

Open a web browser and navigate to your Parsec Server URL:

- **If the web application is enabled:** You should be redirected to the Welcome page.
- **If the web application is not enabled:** You should see the confirmation page stating that the server is running.

.. figure:: ../figures/parsec_server_running.png
    :align: center
    :alt: Parsec Server is up and running

---

.. _doc_hosting_maintenance_downgrade:

Downgrade / Rollback
====================

Downgrading should not be necessary under normal circumstances, but can be
performed if a critical issue arises after an upgrade.

.. warning::

  Parsec does not support reverse database migrations. The only way to roll back
  is to restore your pre-upgrade database and storage backups, which will
  **permanently lose any data changes made after the backup was taken**.

.. warning::

  Before downgrading, take a snapshot/backup of the current broken state
  (see :ref:`Backup and Restore <doc_hosting_maintenance_backup_restore>`)
  in case you need to recover or investigate it later.

#. **Revert the server version:**

   - **Docker:** Change the ``parsec`` image tag in ``parsec-server.docker.yaml`` back to
     ``<OLD_VERSION>`` (see :ref:`Docker upgrade steps <doc_hosting_migration_base_steps_docker>`).
   - **Linux:** Stop ``parsec.service`` and reinstall ``<OLD_VERSION>`` using its corresponding
     ``python-linux-requirements.txt``.

#. **Restore the database and object storage:**

   Replace the current PostgreSQL database and Object Storage data with the backups created
   before upgrading (see :ref:`Backup and Restore <doc_hosting_maintenance_backup_restore>`).

#. **Restart the server:**

   - **Docker:** Run (or :ref:`restart the container <restart_parsec_server_container>`)

     .. code-block:: bash

       docker compose --file parsec-server.docker.yaml down &&
       docker compose --file parsec-server.docker.yaml up --detach

   - **Linux:** Run

     .. code-block:: bash

       systemctl restart parsec.service

     and verify the deployment in your browser.
