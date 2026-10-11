-- Additive migration: existing tables, rows, IDs and public view columns survive.
-- scripts/setup_database.py applies this file once, inside a transaction.
SET search_path TO public;

CREATE INDEX IF NOT EXISTS idx_medicines_pharmacy ON medicines(pharmacy_id);
CREATE INDEX IF NOT EXISTS idx_suppliers_pharmacy ON suppliers(pharmacy_id);
CREATE INDEX IF NOT EXISTS idx_batches_pharmacy_medicine ON batches(pharmacy_id, medicine_id);
CREATE INDEX IF NOT EXISTS idx_purchase_items_batch ON purchase_items(batch_id);
CREATE INDEX IF NOT EXISTS idx_purchase_items_purchase ON purchase_items(purchase_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_batch ON sale_items(batch_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_sale ON sale_items(sale_id);
CREATE INDEX IF NOT EXISTS idx_purchases_pharmacy_date ON purchases(pharmacy_id, purchase_date);
CREATE INDEX IF NOT EXISTS idx_sales_pharmacy_date ON sales(pharmacy_id, sale_date);
CREATE UNIQUE INDEX IF NOT EXISTS uq_users_normalized_email ON users(lower(email));
ALTER TABLE medicines ALTER COLUMN reorder_level SET NOT NULL;

-- Composite foreign keys stop cross-owner relationships even in direct SQL.
ALTER TABLE medicines ADD CONSTRAINT uq_medicine_owner UNIQUE (medicine_id, pharmacy_id);
ALTER TABLE suppliers ADD CONSTRAINT uq_supplier_owner UNIQUE (supplier_id, pharmacy_id);
ALTER TABLE batches ADD CONSTRAINT fk_batch_medicine_owner
    FOREIGN KEY (medicine_id, pharmacy_id) REFERENCES medicines(medicine_id, pharmacy_id);
ALTER TABLE purchases ADD CONSTRAINT fk_purchase_supplier_owner
    FOREIGN KEY (supplier_id, pharmacy_id) REFERENCES suppliers(supplier_id, pharmacy_id);
ALTER TABLE batches ADD CONSTRAINT ck_batch_date_order
    CHECK (manufacture_date IS NULL OR manufacture_date <= expiry_date);
ALTER TABLE pharmacies ADD CONSTRAINT ck_pharmacy_latitude CHECK (latitude BETWEEN -90 AND 90);
ALTER TABLE pharmacies ADD CONSTRAINT ck_pharmacy_longitude CHECK (longitude BETWEEN -180 AND 180);
ALTER TABLE pharmacies ADD CONSTRAINT ck_pharmacy_name CHECK (length(trim(pharmacy_name)) > 0);
ALTER TABLE medicines ADD CONSTRAINT ck_medicine_name CHECK (length(trim(medicine_name)) > 0);
ALTER TABLE suppliers ADD CONSTRAINT ck_supplier_name CHECK (length(trim(supplier_name)) > 0);
ALTER TABLE batches ADD CONSTRAINT ck_batch_number CHECK (length(trim(batch_number)) > 0);

-- Ownership cannot be reassigned after insertion. This also protects existing
-- ledger links if someone updates a parent table outside the application.
CREATE OR REPLACE FUNCTION keep_pharmacy_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.pharmacy_id IS DISTINCT FROM OLD.pharmacy_id THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'The pharmacy owner of a record cannot be changed';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER keep_medicine_owner BEFORE UPDATE ON medicines
    FOR EACH ROW EXECUTE FUNCTION keep_pharmacy_owner();
CREATE TRIGGER keep_supplier_owner BEFORE UPDATE ON suppliers
    FOR EACH ROW EXECUTE FUNCTION keep_pharmacy_owner();
CREATE TRIGGER keep_batch_owner BEFORE UPDATE ON batches
    FOR EACH ROW EXECUTE FUNCTION keep_pharmacy_owner();
CREATE TRIGGER keep_purchase_owner BEFORE UPDATE ON purchases
    FOR EACH ROW EXECUTE FUNCTION keep_pharmacy_owner();
CREATE TRIGGER keep_sale_owner BEFORE UPDATE ON sales
    FOR EACH ROW EXECUTE FUNCTION keep_pharmacy_owner();

CREATE OR REPLACE FUNCTION keep_pharmacy_user() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.user_id IS DISTINCT FROM OLD.user_id THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'A pharmacy cannot be transferred to another user';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER keep_pharmacy_user BEFORE UPDATE ON pharmacies
    FOR EACH ROW EXECUTE FUNCTION keep_pharmacy_user();

CREATE OR REPLACE FUNCTION keep_recorded_batch_medicine() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.medicine_id IS DISTINCT FROM OLD.medicine_id AND
       (EXISTS (SELECT 1 FROM purchase_items WHERE batch_id = OLD.batch_id) OR
        EXISTS (SELECT 1 FROM sale_items WHERE batch_id = OLD.batch_id)) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'A batch with transaction history cannot change medicine';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER keep_recorded_batch_medicine BEFORE UPDATE ON batches
    FOR EACH ROW EXECUTE FUNCTION keep_recorded_batch_medicine();

CREATE OR REPLACE FUNCTION check_stock_before_sale() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    available_stock bigint;
    batch_owner integer;
    sale_owner integer;
    batch_expiry date;
    sold_on date;
    excluded_item integer := NULL;
BEGIN
    -- All inventory writes take the same row lock. A separate SELECT after the
    -- lock sees the committed stock at READ COMMITTED, preventing overselling.
    IF TG_OP = 'UPDATE' THEN
        excluded_item := OLD.sale_item_id;
        PERFORM batch_id FROM batches WHERE batch_id IN (OLD.batch_id, NEW.batch_id)
            ORDER BY batch_id FOR UPDATE;
    ELSE
        PERFORM batch_id FROM batches WHERE batch_id = NEW.batch_id FOR UPDATE;
    END IF;
    SELECT pharmacy_id, expiry_date INTO batch_owner, batch_expiry
        FROM batches WHERE batch_id = NEW.batch_id;
    SELECT pharmacy_id, sale_date::date INTO sale_owner, sold_on
        FROM sales WHERE sale_id = NEW.sale_id;
    IF batch_owner IS NULL OR sale_owner IS NULL OR batch_owner <> sale_owner THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'Sale and batch must belong to the same pharmacy';
    END IF;
    IF sold_on IS NULL OR batch_expiry < sold_on THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'Expired batches cannot be sold';
    END IF;
    SELECT COALESCE((SELECT SUM(quantity) FROM purchase_items WHERE batch_id = NEW.batch_id), 0)
         - COALESCE((SELECT SUM(quantity) FROM sale_items WHERE batch_id = NEW.batch_id
                     AND sale_item_id IS DISTINCT FROM excluded_item), 0)
        INTO available_stock;
    IF NEW.quantity > available_stock THEN
        RAISE EXCEPTION USING ERRCODE = '23514',
            MESSAGE = format('Insufficient stock. Available stock: %s, Requested quantity: %s', available_stock, NEW.quantity);
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER prevent_negative_stock ON sale_items;
CREATE TRIGGER prevent_negative_stock BEFORE INSERT OR UPDATE ON sale_items
    FOR EACH ROW EXECUTE FUNCTION check_stock_before_sale();

CREATE OR REPLACE FUNCTION protect_purchase_stock() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    batch_owner integer;
    purchase_owner integer;
    remaining_purchases bigint;
    sold bigint;
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM batch_id FROM batches WHERE batch_id = NEW.batch_id FOR UPDATE;
    ELSIF TG_OP = 'DELETE' THEN
        PERFORM batch_id FROM batches WHERE batch_id = OLD.batch_id FOR UPDATE;
    ELSE
        PERFORM batch_id FROM batches WHERE batch_id IN (OLD.batch_id, NEW.batch_id)
            ORDER BY batch_id FOR UPDATE;
    END IF;

    IF TG_OP <> 'DELETE' THEN
        SELECT pharmacy_id INTO batch_owner FROM batches WHERE batch_id = NEW.batch_id;
        SELECT pharmacy_id INTO purchase_owner FROM purchases WHERE purchase_id = NEW.purchase_id;
        IF batch_owner IS NULL OR purchase_owner IS NULL OR batch_owner <> purchase_owner THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'Purchase and batch must belong to the same pharmacy';
        END IF;
    END IF;

    IF TG_OP <> 'INSERT' THEN
        SELECT COALESCE(SUM(quantity), 0) INTO remaining_purchases
            FROM purchase_items WHERE batch_id = OLD.batch_id
            AND purchase_item_id <> OLD.purchase_item_id;
        IF TG_OP = 'UPDATE' AND NEW.batch_id = OLD.batch_id THEN
            remaining_purchases := remaining_purchases + NEW.quantity;
        END IF;
        SELECT COALESCE(SUM(quantity), 0) INTO sold FROM sale_items WHERE batch_id = OLD.batch_id;
        IF remaining_purchases < sold THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'Cannot remove purchased stock that has already been sold';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER protect_purchase_stock BEFORE INSERT OR UPDATE OR DELETE ON purchase_items
    FOR EACH ROW EXECUTE FUNCTION protect_purchase_stock();

CREATE OR REPLACE FUNCTION keep_recorded_sale_date() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.sale_date IS DISTINCT FROM OLD.sale_date AND
       EXISTS (SELECT 1 FROM sale_items WHERE sale_id = OLD.sale_id) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'A recorded sale date cannot be changed';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER keep_recorded_sale_date BEFORE UPDATE ON sales
    FOR EACH ROW EXECUTE FUNCTION keep_recorded_sale_date();

-- Append owner columns without breaking the original view column order.
CREATE OR REPLACE VIEW current_inventory_view AS
SELECT m.medicine_id, m.medicine_name, b.batch_id, b.batch_number, b.expiry_date,
       m.reorder_level,
       COALESCE(p.quantity, 0)::bigint AS purchased_quantity,
       COALESCE(s.quantity, 0)::bigint AS sold_quantity,
       (COALESCE(p.quantity, 0) - COALESCE(s.quantity, 0))::bigint AS current_stock,
       b.pharmacy_id
FROM batches b JOIN medicines m ON m.medicine_id = b.medicine_id
LEFT JOIN (SELECT batch_id, SUM(quantity) AS quantity FROM purchase_items GROUP BY batch_id) p USING (batch_id)
LEFT JOIN (SELECT batch_id, SUM(quantity) AS quantity FROM sale_items GROUP BY batch_id) s USING (batch_id);

CREATE OR REPLACE VIEW expiry_analysis_view AS
SELECT m.medicine_name, b.batch_number, b.expiry_date,
       CASE WHEN b.expiry_date < CURRENT_DATE THEN 'Expired'
            WHEN b.expiry_date <= CURRENT_DATE + 30 THEN 'Expiring within 30 days'
            WHEN b.expiry_date <= CURRENT_DATE + 60 THEN 'Expiring within 60 days'
            WHEN b.expiry_date <= CURRENT_DATE + 90 THEN 'Expiring within 90 days'
            ELSE 'Safe' END AS expiry_status,
       b.pharmacy_id, b.batch_id
FROM batches b JOIN medicines m ON m.medicine_id = b.medicine_id;

CREATE OR REPLACE VIEW low_stock_view AS
SELECT medicine_id, medicine_name, batch_id, batch_number, current_stock, reorder_level, pharmacy_id
FROM current_inventory_view WHERE current_stock < reorder_level;

CREATE OR REPLACE VIEW sales_summary_view AS
SELECT m.medicine_id, m.medicine_name, SUM(si.quantity) AS total_units_sold,
       SUM(si.quantity * si.unit_price) AS total_sales_amount, m.pharmacy_id
FROM sale_items si JOIN batches b USING (batch_id) JOIN medicines m USING (medicine_id)
GROUP BY m.medicine_id, m.medicine_name, m.pharmacy_id;

CREATE OR REPLACE VIEW supplier_purchase_summary_view AS
SELECT s.supplier_id, s.supplier_name, SUM(pi.quantity * pi.unit_cost) AS total_purchase_amount,
       s.pharmacy_id
FROM purchases p JOIN suppliers s USING (supplier_id) JOIN purchase_items pi USING (purchase_id)
GROUP BY s.supplier_id, s.supplier_name, s.pharmacy_id;

-- A marker ensures the opt-in synthetic seed never adopts a real account.
CREATE TABLE demo_seed_runs (
    user_id integer PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    seed_version integer NOT NULL,
    days integer NOT NULL CHECK (days >= 365),
    first_sale_date date NOT NULL,
    last_sale_date date NOT NULL,
    created_at timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP
);
