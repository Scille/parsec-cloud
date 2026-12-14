.. Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

.. _doc_hosting_migration_base_steps:

========================
Server Migration: Basics
========================

This section describes the base steps that are common to any server migration.

Each migration guide (e.g. :ref:`Migration 3.10 → 3.11 <doc_hosting_migration_310_to_311>`)
covers the changes specific to the considered version,
and refers to this section for the base common steps.

.. important::

  The steps below assume that you deployed Parsec following the instructions from
  :ref:`Server deployment section <doc_hosting_deployment>`. If you deployed
  Parsec differently, you might need to adapt them to your custom deployment.

#. Backup the data:

   - :ref:`Backing up the database <doc_hosting_maintenance_backup_database>`
   - :ref:`Backing up the storage <doc_hosting_maintenance_backup_storage>`

   .. note::

      Remember to back up the PostgreSQL database *before* the Object Storage
      (see :ref:`Notes on data consistency <doc_hosting_maintenance_backup_restore>`).

#. Upgrade to the new version:

   - **Docker**:

     Upgrade the Parsec Server image tags in your Docker Compose file (the tags
     are used by both the migration and the server services):

     .. code-block:: yaml

        services:
          # ...
          parsec:
            image: ghcr.io/scille/parsec-cloud/parsec-server:<NEW_VERSION>

   - **Linux (direct installation)**:

     Verify the :ref:`base requirements <doc_hosting_deployment_prerequisites>`
     (and the requirements for a
     :ref:`direct installation on Linux server <doc_hosting_deployment_with_linux>`),
     then install the new version:

     .. code-block:: bash

        python -m pip install \
          --require-virtualenv \
          --requirement python-linux-requirements.txt

     .. note::

        The requirements file can be found here: `python-linux-requirements.txt <https://github.com/Scille/parsec-cloud/releases/download/v3.11.1-a.0+dev/python-linux-requirements.txt>`_

#. Apply the database migrations:

   - **Docker**:

     Depending on your Docker Compose file, migrations are applied automatically
     on stack startup (the reference stack uses a dedicated ``pre-parsec``
     one-shot service), simply restart the stack:

     .. code-block:: bash

        docker compose --file parsec-server.docker.yaml down
        docker compose --file parsec-server.docker.yaml up --detach

     Otherwise, apply the migrations manually:

     .. code-block:: bash

        docker compose --file parsec-server.docker.yaml run --rm parsec migrate

   - **Linux (direct installation)**:

     .. code-block:: bash

        python -m parsec migrate

     You can list the migrations to be applied with ``--dry-run`` before applying them:

     .. code-block:: bash

        python -m parsec migrate --dry-run
