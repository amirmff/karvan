from prometheus_client import Gauge

CATALOG_SIZE = Gauge("karvan_catalog_products", "Number of products in the catalog")
