"""Baseline of the nine existing Neon tables. Stamp existing installations."""

from alembic import op

revision = "0001_neon"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Frozen DDL for empty databases, independent of future ORM changes.
    op.execute("""
        CREATE FUNCTION public.set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.updated_at = NOW();
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TABLE public.users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            email text UNIQUE,
            full_name text,
            timezone text DEFAULT 'America/New_York' NOT NULL,
            default_currency char(3) DEFAULT 'USD' NOT NULL,
            status text DEFAULT 'active' NOT NULL,
            created_at timestamptz DEFAULT now() NOT NULL,
            updated_at timestamptz DEFAULT now() NOT NULL,
            CONSTRAINT valid_user_status CHECK (status IN ('pending', 'active', 'disabled'))
        )
    """)
    op.execute("""
        CREATE TABLE public.user_phone_numbers (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES public.users(id),
            phone_number text NOT NULL UNIQUE,
            verified_at timestamptz,
            is_primary boolean DEFAULT true NOT NULL,
            created_at timestamptz DEFAULT now() NOT NULL
        )
    """)
    op.execute("CREATE INDEX idx_phone_numbers_user ON public.user_phone_numbers (user_id)")
    op.execute("""
        CREATE UNIQUE INDEX idx_primary_phone_per_user
        ON public.user_phone_numbers (user_id) WHERE is_primary = true
    """)
    op.execute("""
        CREATE TABLE public.plaid_items (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES public.users(id),
            plaid_item_id text NOT NULL UNIQUE,
            access_token_encrypted bytea NOT NULL,
            institution_id text,
            institution_name text,
            status text DEFAULT 'active' NOT NULL,
            consented_at timestamptz,
            disconnected_at timestamptz,
            created_at timestamptz DEFAULT now() NOT NULL,
            updated_at timestamptz DEFAULT now() NOT NULL,
            UNIQUE (id, user_id),
            CONSTRAINT valid_item_status
                CHECK (status IN ('active', 'login_required', 'disconnected', 'error'))
        )
    """)
    op.execute("CREATE INDEX idx_plaid_items_user ON public.plaid_items (user_id)")
    op.execute("""
        CREATE TABLE public.accounts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES public.users(id),
            item_id uuid NOT NULL,
            plaid_account_id text NOT NULL UNIQUE,
            name text NOT NULL,
            official_name text,
            mask text,
            account_type text,
            account_subtype text,
            iso_currency_code char(3),
            unofficial_currency_code text,
            is_active boolean DEFAULT true NOT NULL,
            created_at timestamptz DEFAULT now() NOT NULL,
            updated_at timestamptz DEFAULT now() NOT NULL,
            UNIQUE (id, user_id),
            FOREIGN KEY (item_id, user_id) REFERENCES public.plaid_items(id, user_id)
        )
    """)
    op.execute("CREATE INDEX idx_accounts_item ON public.accounts (item_id)")
    op.execute("CREATE INDEX idx_accounts_user ON public.accounts (user_id)")
    op.execute("""
        CREATE TABLE public.transactions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES public.users(id),
            account_id uuid,
            source text DEFAULT 'plaid' NOT NULL,
            plaid_transaction_id text,
            pending_transaction_id text,
            amount_cents bigint NOT NULL,
            iso_currency_code char(3),
            unofficial_currency_code text,
            transaction_date date NOT NULL,
            authorized_date date,
            name text NOT NULL,
            merchant_name text,
            payment_channel text,
            category_primary text,
            category_detailed text,
            category_confidence text,
            transaction_type text DEFAULT 'unknown' NOT NULL,
            pending boolean DEFAULT false NOT NULL,
            is_excluded boolean DEFAULT false NOT NULL,
            removed_at timestamptz,
            created_at timestamptz DEFAULT now() NOT NULL,
            updated_at timestamptz DEFAULT now() NOT NULL,
            FOREIGN KEY (account_id, user_id) REFERENCES public.accounts(id, user_id),
            CONSTRAINT manual_transaction_no_plaid_id
                CHECK (source <> 'manual' OR plaid_transaction_id IS NULL),
            CONSTRAINT plaid_transaction_required
                CHECK (source <> 'plaid' OR (plaid_transaction_id IS NOT NULL AND account_id IS NOT NULL)),
            CONSTRAINT valid_transaction_source CHECK (source IN ('plaid', 'manual')),
            CONSTRAINT valid_transaction_type CHECK (transaction_type IN (
                'expense', 'income', 'refund', 'transfer', 'credit_card_payment', 'fee', 'unknown'
            ))
        )
    """)
    op.execute("""
        CREATE INDEX idx_transactions_account_date
        ON public.transactions (account_id, transaction_date DESC)
    """)
    op.execute("""
        CREATE INDEX idx_transactions_active_spending
        ON public.transactions (user_id, transaction_date)
        WHERE removed_at IS NULL AND pending = false AND is_excluded = false
    """)
    op.execute("""
        CREATE INDEX idx_transactions_pending_id
        ON public.transactions (pending_transaction_id) WHERE pending_transaction_id IS NOT NULL
    """)
    op.execute("""
        CREATE UNIQUE INDEX idx_transactions_plaid_id
        ON public.transactions (plaid_transaction_id) WHERE plaid_transaction_id IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX idx_transactions_user_category_date
        ON public.transactions (user_id, category_primary, transaction_date DESC)
    """)
    op.execute("""
        CREATE INDEX idx_transactions_user_date ON public.transactions (user_id, transaction_date DESC)
    """)
    op.execute("""
        CREATE INDEX idx_transactions_user_merchant ON public.transactions (user_id, merchant_name)
    """)
    op.execute("""
        CREATE TABLE public.plaid_sync_state (
            item_id uuid PRIMARY KEY REFERENCES public.plaid_items(id),
            cursor text,
            transactions_update_status text,
            initial_sync_complete boolean DEFAULT false NOT NULL,
            historical_sync_complete boolean DEFAULT false NOT NULL,
            last_attempt_at timestamptz,
            last_success_at timestamptz,
            last_error_code text,
            last_error_message text,
            created_at timestamptz DEFAULT now() NOT NULL,
            updated_at timestamptz DEFAULT now() NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE public.plaid_sync_runs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id uuid NOT NULL REFERENCES public.plaid_items(id),
            status text DEFAULT 'running' NOT NULL,
            trigger_type text NOT NULL,
            starting_cursor text,
            ending_cursor text,
            plaid_request_ids text[],
            pages_fetched integer DEFAULT 0 NOT NULL,
            transactions_added integer DEFAULT 0 NOT NULL,
            transactions_modified integer DEFAULT 0 NOT NULL,
            transactions_removed integer DEFAULT 0 NOT NULL,
            error_code text,
            error_message text,
            started_at timestamptz DEFAULT now() NOT NULL,
            completed_at timestamptz,
            CONSTRAINT valid_sync_status CHECK (status IN ('running', 'completed', 'failed')),
            CONSTRAINT valid_sync_trigger
                CHECK (trigger_type IN ('initial', 'webhook', 'scheduled', 'manual'))
        )
    """)
    op.execute("""
        CREATE INDEX idx_sync_runs_item_date ON public.plaid_sync_runs (item_id, started_at DESC)
    """)
    op.execute("""
        CREATE TABLE public.sync_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id uuid NOT NULL REFERENCES public.plaid_items(id),
            status text DEFAULT 'queued' NOT NULL,
            attempts integer DEFAULT 0 NOT NULL,
            max_attempts integer DEFAULT 5 NOT NULL,
            available_at timestamptz DEFAULT now() NOT NULL,
            locked_at timestamptz,
            completed_at timestamptz,
            last_error text,
            created_at timestamptz DEFAULT now() NOT NULL,
            CONSTRAINT valid_job_status CHECK (status IN ('queued', 'running', 'completed', 'failed'))
        )
    """)
    op.execute("""
        CREATE INDEX idx_sync_jobs_available ON public.sync_jobs (available_at) WHERE status = 'queued'
    """)
    op.execute("""
        CREATE UNIQUE INDEX idx_sync_jobs_running_item ON public.sync_jobs (item_id)
        WHERE status = 'running'
    """)
    op.execute("""
        CREATE TABLE public.webhook_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id uuid REFERENCES public.plaid_items(id),
            provider text DEFAULT 'plaid' NOT NULL,
            webhook_type text NOT NULL,
            webhook_code text NOT NULL,
            payload jsonb NOT NULL,
            status text DEFAULT 'received' NOT NULL,
            attempts integer DEFAULT 0 NOT NULL,
            received_at timestamptz DEFAULT now() NOT NULL,
            processed_at timestamptz,
            last_error text,
            CONSTRAINT valid_webhook_status
                CHECK (status IN ('received', 'processing', 'processed', 'failed'))
        )
    """)
    op.execute("""
        CREATE INDEX idx_webhook_events_item ON public.webhook_events (item_id, received_at DESC)
    """)
    op.execute("""
        CREATE INDEX idx_webhook_events_status ON public.webhook_events (status, received_at)
    """)

    for table in ("users", "plaid_items", "accounts", "transactions", "plaid_sync_state"):
        op.execute(f"""
            CREATE TRIGGER {table}_updated_at BEFORE UPDATE ON public.{table}
            FOR EACH ROW EXECUTE FUNCTION public.set_updated_at()
        """)


def downgrade() -> None:
    raise RuntimeError("Refusing to drop the pre-existing Neon schema.")
