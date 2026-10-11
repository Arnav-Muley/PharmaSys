-- Original project schema, exported without data or credentials.
-- Install only into an empty database, then apply db/migrations in order.
--
-- PostgreSQL database dump
--


-- Dumped from database version 18.6
-- Dumped by pg_dump version 18.6

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: public; Type: SCHEMA; Schema: -; Owner: -
--



--
-- Name: SCHEMA public; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA public IS 'standard public schema';


--
-- Name: check_stock_before_sale(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.check_stock_before_sale() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    available_stock INT;
BEGIN

    SELECT
        COALESCE(SUM(pi.quantity), 0)
        -
        COALESCE((
            SELECT SUM(si.quantity)
            FROM sale_items si
            WHERE si.batch_id = NEW.batch_id
        ), 0)
    INTO available_stock
    FROM purchase_items pi
    WHERE pi.batch_id = NEW.batch_id;

    IF NEW.quantity > available_stock THEN
        RAISE EXCEPTION
        'Insufficient stock. Available stock: %, Requested quantity: %',
        available_stock,
        NEW.quantity;
    END IF;

    RETURN NEW;
END;
$$;


--
-- Name: get_current_stock(integer); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_current_stock(p_medicine_id integer) RETURNS integer
    LANGUAGE plpgsql
    AS $$
DECLARE
    stock INT;
BEGIN
    SELECT COALESCE(SUM(current_stock), 0)
    INTO stock
    FROM current_inventory_view
    WHERE medicine_id = p_medicine_id;

    RETURN stock;
END;
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: batches; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.batches (
    batch_id integer NOT NULL,
    pharmacy_id integer NOT NULL,
    medicine_id integer NOT NULL,
    batch_number character varying(100) NOT NULL,
    manufacture_date date,
    expiry_date date NOT NULL,
    selling_price numeric(10,2),
    CONSTRAINT batches_selling_price_check CHECK ((selling_price >= (0)::numeric))
);


--
-- Name: batches_batch_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.batches_batch_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: batches_batch_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.batches_batch_id_seq OWNED BY public.batches.batch_id;


--
-- Name: medicines; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.medicines (
    medicine_id integer NOT NULL,
    pharmacy_id integer NOT NULL,
    medicine_name character varying(150) NOT NULL,
    generic_name character varying(150),
    category character varying(100),
    manufacturer character varying(150),
    mrp numeric(10,2),
    reorder_level integer DEFAULT 10,
    CONSTRAINT medicines_mrp_check CHECK ((mrp >= (0)::numeric)),
    CONSTRAINT medicines_reorder_level_check CHECK ((reorder_level >= 0))
);


--
-- Name: purchase_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.purchase_items (
    purchase_item_id integer NOT NULL,
    purchase_id integer NOT NULL,
    batch_id integer NOT NULL,
    quantity integer NOT NULL,
    unit_cost numeric(10,2) NOT NULL,
    CONSTRAINT purchase_items_quantity_check CHECK ((quantity > 0)),
    CONSTRAINT purchase_items_unit_cost_check CHECK ((unit_cost >= (0)::numeric))
);


--
-- Name: sale_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sale_items (
    sale_item_id integer NOT NULL,
    sale_id integer NOT NULL,
    batch_id integer NOT NULL,
    quantity integer NOT NULL,
    unit_price numeric(10,2) NOT NULL,
    CONSTRAINT sale_items_quantity_check CHECK ((quantity > 0)),
    CONSTRAINT sale_items_unit_price_check CHECK ((unit_price >= (0)::numeric))
);


--
-- Name: current_inventory_view; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.current_inventory_view AS
 SELECT m.medicine_id,
    m.medicine_name,
    b.batch_id,
    b.batch_number,
    b.expiry_date,
    m.reorder_level,
    COALESCE(sum(pi.quantity), (0)::bigint) AS purchased_quantity,
    COALESCE(( SELECT sum(si.quantity) AS sum
           FROM public.sale_items si
          WHERE (si.batch_id = b.batch_id)), (0)::bigint) AS sold_quantity,
    (COALESCE(sum(pi.quantity), (0)::bigint) - COALESCE(( SELECT sum(si.quantity) AS sum
           FROM public.sale_items si
          WHERE (si.batch_id = b.batch_id)), (0)::bigint)) AS current_stock
   FROM ((public.batches b
     JOIN public.medicines m ON ((b.medicine_id = m.medicine_id)))
     LEFT JOIN public.purchase_items pi ON ((b.batch_id = pi.batch_id)))
  GROUP BY m.medicine_id, m.medicine_name, m.reorder_level, b.batch_id, b.batch_number, b.expiry_date;


--
-- Name: expiry_analysis_view; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.expiry_analysis_view AS
 SELECT m.medicine_name,
    b.batch_number,
    b.expiry_date,
        CASE
            WHEN (b.expiry_date < CURRENT_DATE) THEN 'Expired'::text
            WHEN (b.expiry_date <= (CURRENT_DATE + '30 days'::interval)) THEN 'Expiring within 30 days'::text
            WHEN (b.expiry_date <= (CURRENT_DATE + '60 days'::interval)) THEN 'Expiring within 60 days'::text
            WHEN (b.expiry_date <= (CURRENT_DATE + '90 days'::interval)) THEN 'Expiring within 90 days'::text
            ELSE 'Safe'::text
        END AS expiry_status
   FROM (public.batches b
     JOIN public.medicines m ON ((b.medicine_id = m.medicine_id)));


--
-- Name: low_stock_view; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.low_stock_view AS
 SELECT medicine_id,
    medicine_name,
    batch_id,
    batch_number,
    current_stock,
    reorder_level
   FROM public.current_inventory_view
  WHERE (current_stock < reorder_level);


--
-- Name: medicines_medicine_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.medicines_medicine_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: medicines_medicine_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.medicines_medicine_id_seq OWNED BY public.medicines.medicine_id;


--
-- Name: pharmacies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pharmacies (
    pharmacy_id integer NOT NULL,
    user_id integer NOT NULL,
    pharmacy_name character varying(150) NOT NULL,
    address text,
    city character varying(100),
    state character varying(100),
    latitude numeric(9,6),
    longitude numeric(9,6)
);


--
-- Name: pharmacies_pharmacy_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.pharmacies_pharmacy_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: pharmacies_pharmacy_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.pharmacies_pharmacy_id_seq OWNED BY public.pharmacies.pharmacy_id;


--
-- Name: purchase_items_purchase_item_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.purchase_items_purchase_item_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: purchase_items_purchase_item_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.purchase_items_purchase_item_id_seq OWNED BY public.purchase_items.purchase_item_id;


--
-- Name: purchases; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.purchases (
    purchase_id integer NOT NULL,
    pharmacy_id integer NOT NULL,
    supplier_id integer NOT NULL,
    invoice_number character varying(100),
    purchase_date date DEFAULT CURRENT_DATE
);


--
-- Name: purchases_purchase_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.purchases_purchase_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: purchases_purchase_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.purchases_purchase_id_seq OWNED BY public.purchases.purchase_id;


--
-- Name: sale_items_sale_item_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sale_items_sale_item_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sale_items_sale_item_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sale_items_sale_item_id_seq OWNED BY public.sale_items.sale_item_id;


--
-- Name: sales; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sales (
    sale_id integer NOT NULL,
    pharmacy_id integer NOT NULL,
    sale_date timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: sales_sale_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sales_sale_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sales_sale_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sales_sale_id_seq OWNED BY public.sales.sale_id;


--
-- Name: sales_summary_view; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.sales_summary_view AS
 SELECT m.medicine_id,
    m.medicine_name,
    sum(si.quantity) AS total_units_sold,
    sum(((si.quantity)::numeric * si.unit_price)) AS total_sales_amount
   FROM ((public.sale_items si
     JOIN public.batches b ON ((si.batch_id = b.batch_id)))
     JOIN public.medicines m ON ((b.medicine_id = m.medicine_id)))
  GROUP BY m.medicine_id, m.medicine_name;


--
-- Name: suppliers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.suppliers (
    supplier_id integer NOT NULL,
    pharmacy_id integer NOT NULL,
    supplier_name character varying(150) NOT NULL,
    contact_person character varying(100),
    phone character varying(20),
    email character varying(150),
    address text
);


--
-- Name: supplier_purchase_summary_view; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.supplier_purchase_summary_view AS
 SELECT s.supplier_id,
    s.supplier_name,
    sum(((pi.quantity)::numeric * pi.unit_cost)) AS total_purchase_amount
   FROM ((public.purchases p
     JOIN public.suppliers s ON ((p.supplier_id = s.supplier_id)))
     JOIN public.purchase_items pi ON ((p.purchase_id = pi.purchase_id)))
  GROUP BY s.supplier_id, s.supplier_name;


--
-- Name: suppliers_supplier_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.suppliers_supplier_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: suppliers_supplier_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.suppliers_supplier_id_seq OWNED BY public.suppliers.supplier_id;


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    user_id integer NOT NULL,
    full_name character varying(100) NOT NULL,
    email character varying(150) NOT NULL,
    password_hash character varying(255) NOT NULL,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP
);


--
-- Name: users_user_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_user_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: users_user_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_user_id_seq OWNED BY public.users.user_id;


--
-- Name: batches batch_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.batches ALTER COLUMN batch_id SET DEFAULT nextval('public.batches_batch_id_seq'::regclass);


--
-- Name: medicines medicine_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.medicines ALTER COLUMN medicine_id SET DEFAULT nextval('public.medicines_medicine_id_seq'::regclass);


--
-- Name: pharmacies pharmacy_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pharmacies ALTER COLUMN pharmacy_id SET DEFAULT nextval('public.pharmacies_pharmacy_id_seq'::regclass);


--
-- Name: purchase_items purchase_item_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.purchase_items ALTER COLUMN purchase_item_id SET DEFAULT nextval('public.purchase_items_purchase_item_id_seq'::regclass);


--
-- Name: purchases purchase_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.purchases ALTER COLUMN purchase_id SET DEFAULT nextval('public.purchases_purchase_id_seq'::regclass);


--
-- Name: sale_items sale_item_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sale_items ALTER COLUMN sale_item_id SET DEFAULT nextval('public.sale_items_sale_item_id_seq'::regclass);


--
-- Name: sales sale_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sales ALTER COLUMN sale_id SET DEFAULT nextval('public.sales_sale_id_seq'::regclass);


--
-- Name: suppliers supplier_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.suppliers ALTER COLUMN supplier_id SET DEFAULT nextval('public.suppliers_supplier_id_seq'::regclass);


--
-- Name: users user_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN user_id SET DEFAULT nextval('public.users_user_id_seq'::regclass);


--
-- Name: batches batches_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.batches
    ADD CONSTRAINT batches_pkey PRIMARY KEY (batch_id);


--
-- Name: medicines medicines_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.medicines
    ADD CONSTRAINT medicines_pkey PRIMARY KEY (medicine_id);


--
-- Name: pharmacies pharmacies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pharmacies
    ADD CONSTRAINT pharmacies_pkey PRIMARY KEY (pharmacy_id);


--
-- Name: pharmacies pharmacies_user_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pharmacies
    ADD CONSTRAINT pharmacies_user_id_key UNIQUE (user_id);


--
-- Name: purchase_items purchase_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.purchase_items
    ADD CONSTRAINT purchase_items_pkey PRIMARY KEY (purchase_item_id);


--
-- Name: purchases purchases_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.purchases
    ADD CONSTRAINT purchases_pkey PRIMARY KEY (purchase_id);


--
-- Name: sale_items sale_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sale_items
    ADD CONSTRAINT sale_items_pkey PRIMARY KEY (sale_item_id);


--
-- Name: sales sales_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sales
    ADD CONSTRAINT sales_pkey PRIMARY KEY (sale_id);


--
-- Name: suppliers suppliers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.suppliers
    ADD CONSTRAINT suppliers_pkey PRIMARY KEY (supplier_id);


--
-- Name: users users_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_email_key UNIQUE (email);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (user_id);


--
-- Name: sale_items prevent_negative_stock; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER prevent_negative_stock BEFORE INSERT ON public.sale_items FOR EACH ROW EXECUTE FUNCTION public.check_stock_before_sale();


--
-- Name: batches fk_batch_medicine; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.batches
    ADD CONSTRAINT fk_batch_medicine FOREIGN KEY (medicine_id) REFERENCES public.medicines(medicine_id) ON DELETE RESTRICT;


--
-- Name: batches fk_batch_pharmacy; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.batches
    ADD CONSTRAINT fk_batch_pharmacy FOREIGN KEY (pharmacy_id) REFERENCES public.pharmacies(pharmacy_id) ON DELETE CASCADE;


--
-- Name: medicines fk_medicine_pharmacy; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.medicines
    ADD CONSTRAINT fk_medicine_pharmacy FOREIGN KEY (pharmacy_id) REFERENCES public.pharmacies(pharmacy_id) ON DELETE CASCADE;


--
-- Name: pharmacies fk_pharmacy_user; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pharmacies
    ADD CONSTRAINT fk_pharmacy_user FOREIGN KEY (user_id) REFERENCES public.users(user_id) ON DELETE CASCADE;


--
-- Name: purchase_items fk_purchase_item_batch; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.purchase_items
    ADD CONSTRAINT fk_purchase_item_batch FOREIGN KEY (batch_id) REFERENCES public.batches(batch_id) ON DELETE RESTRICT;


--
-- Name: purchase_items fk_purchase_item_purchase; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.purchase_items
    ADD CONSTRAINT fk_purchase_item_purchase FOREIGN KEY (purchase_id) REFERENCES public.purchases(purchase_id) ON DELETE CASCADE;


--
-- Name: purchases fk_purchase_pharmacy; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.purchases
    ADD CONSTRAINT fk_purchase_pharmacy FOREIGN KEY (pharmacy_id) REFERENCES public.pharmacies(pharmacy_id) ON DELETE CASCADE;


--
-- Name: purchases fk_purchase_supplier; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.purchases
    ADD CONSTRAINT fk_purchase_supplier FOREIGN KEY (supplier_id) REFERENCES public.suppliers(supplier_id) ON DELETE RESTRICT;


--
-- Name: sale_items fk_sale_item_batch; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sale_items
    ADD CONSTRAINT fk_sale_item_batch FOREIGN KEY (batch_id) REFERENCES public.batches(batch_id) ON DELETE RESTRICT;


--
-- Name: sale_items fk_sale_item_sale; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sale_items
    ADD CONSTRAINT fk_sale_item_sale FOREIGN KEY (sale_id) REFERENCES public.sales(sale_id) ON DELETE CASCADE;


--
-- Name: sales fk_sale_pharmacy; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sales
    ADD CONSTRAINT fk_sale_pharmacy FOREIGN KEY (pharmacy_id) REFERENCES public.pharmacies(pharmacy_id) ON DELETE CASCADE;


--
-- Name: suppliers fk_supplier_pharmacy; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.suppliers
    ADD CONSTRAINT fk_supplier_pharmacy FOREIGN KEY (pharmacy_id) REFERENCES public.pharmacies(pharmacy_id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--
