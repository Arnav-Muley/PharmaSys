-- Audited corrections and dated returns. Existing transactions retain their IDs.
ALTER TABLE sales ADD COLUMN revision integer NOT NULL DEFAULT 0;
ALTER TABLE purchases ADD COLUMN revision integer NOT NULL DEFAULT 0;
ALTER TABLE sale_items DROP CONSTRAINT sale_items_quantity_check;
ALTER TABLE sale_items ADD CONSTRAINT sale_items_quantity_check CHECK (quantity >= 0);
ALTER TABLE purchase_items DROP CONSTRAINT purchase_items_quantity_check;
ALTER TABLE purchase_items ADD CONSTRAINT purchase_items_quantity_check CHECK (quantity >= 0);

CREATE TABLE transaction_audit (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pharmacy_id integer NOT NULL REFERENCES pharmacies(pharmacy_id),
    user_id integer NOT NULL REFERENCES users(user_id),
    sale_id integer REFERENCES sales(sale_id),
    purchase_id integer REFERENCES purchases(purchase_id),
    action text NOT NULL CHECK (action IN ('correction', 'return')),
    reason text NOT NULL CHECK (length(trim(reason)) BETWEEN 3 AND 1000),
    before_snapshot jsonb NOT NULL,
    after_snapshot jsonb NOT NULL,
    created_at timestamp NOT NULL DEFAULT clock_timestamp(),
    CHECK ((sale_id IS NULL) <> (purchase_id IS NULL))
);
CREATE TABLE transaction_returns (
    return_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    audit_id bigint NOT NULL REFERENCES transaction_audit(audit_id),
    sale_item_id integer REFERENCES sale_items(sale_item_id),
    purchase_item_id integer REFERENCES purchase_items(purchase_item_id),
    batch_id integer NOT NULL REFERENCES batches(batch_id),
    quantity integer NOT NULL CHECK (quantity > 0),
    restock boolean NOT NULL DEFAULT false,
    created_at timestamp NOT NULL DEFAULT clock_timestamp(),
    CHECK ((sale_item_id IS NULL) <> (purchase_item_id IS NULL)),
    CHECK (purchase_item_id IS NULL OR NOT restock)
);
CREATE INDEX idx_returns_sale ON transaction_returns(sale_item_id);
CREATE INDEX idx_returns_purchase ON transaction_returns(purchase_item_id);
CREATE INDEX idx_returns_batch ON transaction_returns(batch_id);
CREATE INDEX idx_audit_sale ON transaction_audit(sale_id);
CREATE INDEX idx_audit_purchase ON transaction_audit(purchase_id);

CREATE FUNCTION keep_audit_history() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Audit and return history cannot be changed or removed';
END;
$$;
CREATE TRIGGER keep_audit_history BEFORE UPDATE OR DELETE ON transaction_audit
    FOR EACH ROW EXECUTE FUNCTION keep_audit_history();
CREATE TRIGGER keep_return_history BEFORE UPDATE OR DELETE ON transaction_returns
    FOR EACH ROW EXECUTE FUNCTION keep_audit_history();

CREATE VIEW return_stock_movements AS
SELECT r.batch_id, r.created_at AS moment,
       CASE WHEN r.purchase_item_id IS NOT NULL THEN -r.quantity
            WHEN r.restock THEN r.quantity ELSE 0 END AS delta,
       b.pharmacy_id
FROM transaction_returns r JOIN batches b USING(batch_id);

CREATE OR REPLACE VIEW current_inventory_view AS
SELECT m.medicine_id,m.medicine_name,b.batch_id,b.batch_number,b.expiry_date,m.reorder_level,
       COALESCE(p.quantity,0)::bigint AS purchased_quantity,
       COALESCE(s.quantity,0)::bigint AS sold_quantity,
       (COALESCE(o.quantity,0)+COALESCE(p.quantity,0)-COALESCE(s.quantity,0)+COALESCE(r.delta,0))::bigint AS current_stock,
       b.pharmacy_id, COALESCE(o.quantity,0)::bigint AS opening_quantity,
       COALESCE(r.delta,0)::bigint AS return_stock_change
FROM batches b JOIN medicines m ON m.medicine_id=b.medicine_id
LEFT JOIN (SELECT batch_id,SUM(quantity) AS quantity FROM purchase_items GROUP BY batch_id) p USING(batch_id)
LEFT JOIN (SELECT batch_id,SUM(quantity) AS quantity FROM sale_items GROUP BY batch_id) s USING(batch_id)
LEFT JOIN stock_openings o USING(batch_id)
LEFT JOIN (SELECT batch_id,SUM(delta) AS delta FROM return_stock_movements GROUP BY batch_id) r USING(batch_id);

CREATE VIEW net_sale_items AS
SELECT i.sale_item_id,i.sale_id,i.batch_id,
       (i.quantity-COALESCE(r.quantity,0))::bigint AS quantity,i.unit_price
FROM sale_items i LEFT JOIN (SELECT sale_item_id,SUM(quantity) AS quantity
    FROM transaction_returns GROUP BY sale_item_id) r USING(sale_item_id);
CREATE VIEW net_purchase_items AS
SELECT i.purchase_item_id,i.purchase_id,i.batch_id,
       (i.quantity-COALESCE(r.quantity,0))::bigint AS quantity,i.unit_cost
FROM purchase_items i LEFT JOIN (SELECT purchase_item_id,SUM(quantity) AS quantity
    FROM transaction_returns GROUP BY purchase_item_id) r USING(purchase_item_id);

CREATE OR REPLACE VIEW sales_summary_view AS
SELECT m.medicine_id,m.medicine_name,SUM(si.quantity)::bigint AS total_units_sold,
       SUM(si.quantity*si.unit_price) AS total_sales_amount,m.pharmacy_id
FROM net_sale_items si JOIN batches b USING(batch_id) JOIN medicines m USING(medicine_id)
GROUP BY m.medicine_id,m.medicine_name,m.pharmacy_id;
CREATE OR REPLACE VIEW supplier_purchase_summary_view AS
SELECT s.supplier_id,s.supplier_name,SUM(pi.quantity*pi.unit_cost) AS total_purchase_amount,s.pharmacy_id
FROM purchases p JOIN suppliers s USING(supplier_id) JOIN net_purchase_items pi USING(purchase_id)
GROUP BY s.supplier_id,s.supplier_name,s.pharmacy_id;

CREATE VIEW stock_movements AS
SELECT i.batch_id,p.pharmacy_id,p.purchase_date::timestamp AS moment,i.quantity::bigint AS delta,1 AS ordering
FROM purchase_items i JOIN purchases p USING(purchase_id)
UNION ALL SELECT i.batch_id,s.pharmacy_id,s.sale_date,-i.quantity::bigint,2 FROM sale_items i JOIN sales s USING(sale_id)
UNION ALL SELECT batch_id,pharmacy_id,opening_date::timestamp,quantity::bigint,0 FROM stock_openings
UNION ALL SELECT batch_id,pharmacy_id,moment,delta::bigint,3 FROM return_stock_movements;

CREATE FUNCTION validate_return() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    item_quantity bigint; returned bigint; item_batch integer; parent_id integer;
    owner_id integer; audit_row transaction_audit%ROWTYPE;
BEGIN
    PERFORM batch_id FROM batches WHERE batch_id=NEW.batch_id FOR UPDATE;
    SELECT * INTO audit_row FROM transaction_audit WHERE audit_id=NEW.audit_id;
    IF NEW.sale_item_id IS NOT NULL THEN
        SELECT i.quantity,i.batch_id,s.sale_id,s.pharmacy_id INTO item_quantity,item_batch,parent_id,owner_id
        FROM sale_items i JOIN sales s USING(sale_id) WHERE i.sale_item_id=NEW.sale_item_id;
        SELECT COALESCE(SUM(quantity),0) INTO returned FROM transaction_returns WHERE sale_item_id=NEW.sale_item_id;
        IF audit_row.sale_id IS DISTINCT FROM parent_id THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Return does not match its sale';
        END IF;
        IF NEW.restock AND EXISTS(SELECT 1 FROM batches WHERE batch_id=NEW.batch_id AND expiry_date<CURRENT_DATE) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expired returns cannot be restocked';
        END IF;
    ELSE
        SELECT i.quantity,i.batch_id,p.purchase_id,p.pharmacy_id INTO item_quantity,item_batch,parent_id,owner_id
        FROM purchase_items i JOIN purchases p USING(purchase_id) WHERE i.purchase_item_id=NEW.purchase_item_id;
        SELECT COALESCE(SUM(quantity),0) INTO returned FROM transaction_returns WHERE purchase_item_id=NEW.purchase_item_id;
        IF audit_row.purchase_id IS DISTINCT FROM parent_id THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Return does not match its purchase';
        END IF;
        IF NEW.quantity>(SELECT current_stock FROM current_inventory_view WHERE batch_id=NEW.batch_id) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Insufficient stock for supplier return';
        END IF;
    END IF;
    IF item_batch IS DISTINCT FROM NEW.batch_id OR audit_row.pharmacy_id IS DISTINCT FROM owner_id
       OR audit_row.action IS DISTINCT FROM 'return' OR NEW.quantity+returned>item_quantity THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid return quantity or owner';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER validate_return BEFORE INSERT ON transaction_returns FOR EACH ROW EXECUTE FUNCTION validate_return();

CREATE FUNCTION protect_returned_item() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (TG_TABLE_NAME='sale_items' AND EXISTS(SELECT 1 FROM transaction_returns WHERE sale_item_id=OLD.sale_item_id)) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Returned items cannot be edited';
    END IF;
    RETURN NEW;
END;
$$;
-- Separate functions avoid referencing a column absent from the trigger record.
CREATE FUNCTION protect_returned_purchase_item() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS(SELECT 1 FROM transaction_returns WHERE purchase_item_id=OLD.purchase_item_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Returned items cannot be edited';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER protect_returned_item BEFORE UPDATE ON sale_items FOR EACH ROW EXECUTE FUNCTION protect_returned_item();
CREATE TRIGGER protect_returned_item BEFORE UPDATE ON purchase_items FOR EACH ROW EXECUTE FUNCTION protect_returned_purchase_item();

CREATE OR REPLACE FUNCTION check_stock_before_sale() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE available_stock bigint; old_quantity integer:=0; batch_owner integer; sale_owner integer; batch_expiry date; sold_on date;
BEGIN
    IF TG_OP='UPDATE' THEN
        PERFORM batch_id FROM batches WHERE batch_id IN (OLD.batch_id,NEW.batch_id) ORDER BY batch_id FOR UPDATE;
        IF OLD.batch_id=NEW.batch_id THEN old_quantity:=OLD.quantity; END IF;
    ELSE
        PERFORM batch_id FROM batches WHERE batch_id=NEW.batch_id FOR UPDATE;
    END IF;
    SELECT pharmacy_id,expiry_date INTO batch_owner,batch_expiry FROM batches WHERE batch_id=NEW.batch_id;
    SELECT pharmacy_id,sale_date::date INTO sale_owner,sold_on FROM sales WHERE sale_id=NEW.sale_id;
    IF batch_owner IS NULL OR sale_owner IS NULL OR batch_owner<>sale_owner THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Sale and batch must belong to the same pharmacy';
    END IF;
    IF sold_on IS NULL OR (batch_expiry<sold_on AND NEW.quantity>0) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Expired batches cannot be sold';
    END IF;
    SELECT current_stock+old_quantity INTO available_stock FROM current_inventory_view WHERE batch_id=NEW.batch_id;
    IF NEW.quantity>available_stock THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Insufficient stock for sale';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION protect_purchase_stock() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE new_quantity integer:=0; available_stock bigint;
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM batch_id FROM batches WHERE batch_id=NEW.batch_id FOR UPDATE;
    ELSIF TG_OP='DELETE' THEN
        PERFORM batch_id FROM batches WHERE batch_id=OLD.batch_id FOR UPDATE;
    ELSE
        PERFORM batch_id FROM batches WHERE batch_id IN (OLD.batch_id,NEW.batch_id) ORDER BY batch_id FOR UPDATE;
        IF OLD.batch_id=NEW.batch_id THEN new_quantity:=NEW.quantity; END IF;
    END IF;
    IF TG_OP<>'DELETE' AND NOT EXISTS(SELECT 1 FROM batches b JOIN purchases p ON p.pharmacy_id=b.pharmacy_id
        WHERE b.batch_id=NEW.batch_id AND p.purchase_id=NEW.purchase_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Purchase and batch must belong to the same pharmacy';
    END IF;
    IF TG_OP<>'INSERT' THEN
        SELECT current_stock-OLD.quantity+new_quantity INTO available_stock FROM current_inventory_view WHERE batch_id=OLD.batch_id;
        IF available_stock<0 THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Cannot remove purchased stock already consumed'; END IF;
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
