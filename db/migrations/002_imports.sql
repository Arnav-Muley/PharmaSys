-- Persistent import previews and real opening balances. Existing ledger rows
-- are preserved; purchased_quantity continues to mean recorded purchases only.
SET search_path TO public;

CREATE TABLE import_uploads (
    import_id uuid PRIMARY KEY,
    pharmacy_id integer NOT NULL REFERENCES pharmacies(pharmacy_id) ON DELETE CASCADE,
    user_id integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    filename text NOT NULL,
    file_hash text NOT NULL,
    headers jsonb NOT NULL DEFAULT '[]'::jsonb,
    rows jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at timestamptz NOT NULL DEFAULT (CURRENT_TIMESTAMP + INTERVAL '24 hours'),
    review_id uuid,
    review_rows jsonb,
    status text NOT NULL DEFAULT 'staged' CHECK (status IN ('staged', 'committed')),
    result jsonb,
    committed_at timestamptz
);
CREATE INDEX idx_import_uploads_owner ON import_uploads(pharmacy_id, user_id, created_at DESC);
CREATE INDEX idx_import_uploads_hash ON import_uploads(pharmacy_id, file_hash);

CREATE TABLE stock_openings (
    opening_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pharmacy_id integer NOT NULL REFERENCES pharmacies(pharmacy_id) ON DELETE RESTRICT,
    batch_id integer NOT NULL UNIQUE REFERENCES batches(batch_id) ON DELETE RESTRICT,
    opening_date date NOT NULL,
    quantity integer NOT NULL CHECK (quantity > 0 AND quantity <= 1000000),
    unit_cost numeric(10,2) NOT NULL DEFAULT 0 CHECK (unit_cost >= 0),
    import_id uuid NOT NULL REFERENCES import_uploads(import_id) ON DELETE RESTRICT
);
CREATE INDEX idx_stock_openings_owner ON stock_openings(pharmacy_id);

CREATE TABLE import_records (
    record_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pharmacy_id integer NOT NULL REFERENCES pharmacies(pharmacy_id) ON DELETE RESTRICT,
    kind text NOT NULL CHECK (kind IN ('opening', 'purchase', 'sale')),
    reference text NOT NULL CHECK (length(trim(reference)) > 0),
    batch_id integer NOT NULL REFERENCES batches(batch_id) ON DELETE RESTRICT,
    row_hash text NOT NULL,
    import_id uuid NOT NULL REFERENCES import_uploads(import_id) ON DELETE RESTRICT,
    purchase_id integer REFERENCES purchases(purchase_id) ON DELETE RESTRICT,
    sale_id integer REFERENCES sales(sale_id) ON DELETE RESTRICT,
    UNIQUE (pharmacy_id, kind, reference, batch_id),
    CHECK ((kind = 'opening' AND purchase_id IS NULL AND sale_id IS NULL)
        OR (kind = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL)
        OR (kind = 'sale' AND sale_id IS NOT NULL AND purchase_id IS NULL))
);
CREATE INDEX idx_import_records_upload ON import_records(import_id);

CREATE FUNCTION protect_import_upload_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pharmacies WHERE pharmacy_id=NEW.pharmacy_id AND user_id=NEW.user_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Import owner must own the pharmacy';
    END IF;
    IF TG_OP='UPDATE' AND (NEW.pharmacy_id IS DISTINCT FROM OLD.pharmacy_id
        OR NEW.user_id IS DISTINCT FROM OLD.user_id OR NEW.import_id IS DISTINCT FROM OLD.import_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Import ownership cannot be changed';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER protect_import_upload_owner BEFORE INSERT OR UPDATE ON import_uploads
    FOR EACH ROW EXECUTE FUNCTION protect_import_upload_owner();

CREATE FUNCTION protect_import_record() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP<>'INSERT' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recorded import identities cannot be changed or removed';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM batches WHERE batch_id=NEW.batch_id AND pharmacy_id=NEW.pharmacy_id)
        OR NOT EXISTS (SELECT 1 FROM import_uploads WHERE import_id=NEW.import_id AND pharmacy_id=NEW.pharmacy_id)
        OR (NEW.purchase_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM purchases WHERE purchase_id=NEW.purchase_id AND pharmacy_id=NEW.pharmacy_id))
        OR (NEW.sale_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM sales WHERE sale_id=NEW.sale_id AND pharmacy_id=NEW.pharmacy_id)) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Imported record and ledger must belong to the same pharmacy';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER protect_import_record BEFORE INSERT OR UPDATE OR DELETE ON import_records
    FOR EACH ROW EXECUTE FUNCTION protect_import_record();

CREATE FUNCTION protect_opening_stock() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP<>'INSERT' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Opening balances cannot be changed or removed';
    END IF;
    PERFORM batch_id FROM batches WHERE batch_id=NEW.batch_id FOR UPDATE;
    IF NOT EXISTS (SELECT 1 FROM batches WHERE batch_id=NEW.batch_id AND pharmacy_id=NEW.pharmacy_id)
        OR NOT EXISTS (SELECT 1 FROM import_uploads WHERE import_id=NEW.import_id AND pharmacy_id=NEW.pharmacy_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Opening balance and import must belong to the batch pharmacy';
    END IF;
    IF NEW.opening_date>CURRENT_DATE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='An opening balance cannot be dated in the future';
    END IF;
    IF EXISTS (SELECT 1 FROM purchase_items i JOIN purchases p USING(purchase_id)
        WHERE i.batch_id=NEW.batch_id AND p.purchase_date<NEW.opening_date)
        OR EXISTS (SELECT 1 FROM sale_items i JOIN sales s USING(sale_id)
        WHERE i.batch_id=NEW.batch_id AND s.sale_date::date<NEW.opening_date) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Opening balance must precede the first recorded batch movement';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER protect_opening_stock BEFORE INSERT OR UPDATE OR DELETE ON stock_openings
    FOR EACH ROW EXECUTE FUNCTION protect_opening_stock();

CREATE OR REPLACE VIEW current_inventory_view AS
SELECT m.medicine_id,m.medicine_name,b.batch_id,b.batch_number,b.expiry_date,m.reorder_level,
       COALESCE(p.quantity,0)::bigint AS purchased_quantity,
       COALESCE(s.quantity,0)::bigint AS sold_quantity,
       (COALESCE(o.quantity,0)+COALESCE(p.quantity,0)-COALESCE(s.quantity,0))::bigint AS current_stock,
       b.pharmacy_id,
       COALESCE(o.quantity,0)::bigint AS opening_quantity
FROM batches b JOIN medicines m ON m.medicine_id=b.medicine_id
LEFT JOIN (SELECT batch_id,SUM(quantity) AS quantity FROM purchase_items GROUP BY batch_id) p USING(batch_id)
LEFT JOIN (SELECT batch_id,SUM(quantity) AS quantity FROM sale_items GROUP BY batch_id) s USING(batch_id)
LEFT JOIN stock_openings o USING(batch_id);

CREATE OR REPLACE FUNCTION check_stock_before_sale() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    available_stock bigint;
    batch_owner integer;
    sale_owner integer;
    batch_expiry date;
    sold_on date;
    excluded_item integer := NULL;
BEGIN
    IF TG_OP='UPDATE' THEN
        excluded_item:=OLD.sale_item_id;
        PERFORM batch_id FROM batches WHERE batch_id IN (OLD.batch_id,NEW.batch_id) ORDER BY batch_id FOR UPDATE;
    ELSE
        PERFORM batch_id FROM batches WHERE batch_id=NEW.batch_id FOR UPDATE;
    END IF;
    SELECT pharmacy_id,expiry_date INTO batch_owner,batch_expiry FROM batches WHERE batch_id=NEW.batch_id;
    SELECT pharmacy_id,sale_date::date INTO sale_owner,sold_on FROM sales WHERE sale_id=NEW.sale_id;
    IF batch_owner IS NULL OR sale_owner IS NULL OR batch_owner<>sale_owner THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Sale and batch must belong to the same pharmacy';
    END IF;
    IF sold_on IS NULL OR batch_expiry<sold_on THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expired batches cannot be sold';
    END IF;
    SELECT COALESCE((SELECT quantity FROM stock_openings WHERE batch_id=NEW.batch_id AND opening_date<=sold_on),0)
        + COALESCE((SELECT SUM(quantity) FROM purchase_items WHERE batch_id=NEW.batch_id),0)
        - COALESCE((SELECT SUM(quantity) FROM sale_items WHERE batch_id=NEW.batch_id AND sale_item_id IS DISTINCT FROM excluded_item),0)
        INTO available_stock;
    IF NEW.quantity>available_stock THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=format('Insufficient stock. Available stock: %s, Requested quantity: %s',available_stock,NEW.quantity);
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION protect_purchase_stock() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    remaining_purchases bigint;
    opening_quantity bigint;
    sold bigint;
    batch_owner integer;
    purchase_owner integer;
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM batch_id FROM batches WHERE batch_id=NEW.batch_id FOR UPDATE;
    ELSIF TG_OP='DELETE' THEN
        PERFORM batch_id FROM batches WHERE batch_id=OLD.batch_id FOR UPDATE;
    ELSE
        PERFORM batch_id FROM batches WHERE batch_id IN (OLD.batch_id,NEW.batch_id) ORDER BY batch_id FOR UPDATE;
    END IF;
    IF TG_OP<>'DELETE' THEN
        SELECT pharmacy_id INTO batch_owner FROM batches WHERE batch_id=NEW.batch_id;
        SELECT pharmacy_id INTO purchase_owner FROM purchases WHERE purchase_id=NEW.purchase_id;
        IF batch_owner IS NULL OR purchase_owner IS NULL OR batch_owner<>purchase_owner THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Purchase and batch must belong to the same pharmacy';
        END IF;
    END IF;
    IF TG_OP<>'INSERT' THEN
        SELECT COALESCE(SUM(quantity),0) INTO remaining_purchases FROM purchase_items
            WHERE batch_id=OLD.batch_id AND purchase_item_id<>OLD.purchase_item_id;
        IF TG_OP='UPDATE' AND NEW.batch_id=OLD.batch_id THEN
            remaining_purchases:=remaining_purchases+NEW.quantity;
        END IF;
        SELECT COALESCE(SUM(quantity),0) INTO opening_quantity FROM stock_openings WHERE batch_id=OLD.batch_id;
        SELECT COALESCE(SUM(quantity),0) INTO sold FROM sale_items WHERE batch_id=OLD.batch_id;
        IF remaining_purchases+opening_quantity<sold THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Cannot remove purchased stock that has already been sold';
        END IF;
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION keep_recorded_batch_medicine() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.medicine_id IS DISTINCT FROM OLD.medicine_id AND
        (EXISTS (SELECT 1 FROM purchase_items WHERE batch_id=OLD.batch_id)
        OR EXISTS (SELECT 1 FROM sale_items WHERE batch_id=OLD.batch_id)
        OR EXISTS (SELECT 1 FROM stock_openings WHERE batch_id=OLD.batch_id)) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='A batch with transaction history cannot change medicine';
    END IF;
    RETURN NEW;
END;
$$;
