import from agents { stock_lookup, description_lookup, sell_stock, restock_stock }

with entry {
    assert stock_lookup(" a100 ", "north") == "12";
    assert stock_lookup("B200", "north") == "0";
    assert stock_lookup("missing", "north") == "Unknown SKU";
    assert description_lookup("missing", "north") == "Unknown SKU";
    assert description_lookup("A100", "north") == "USB-C charging cable";
    assert stock_lookup("A100", "south") == "3";

    assert sell_stock("A100", "north", 4) == "8";
    assert sell_stock("A100", "north", 9) == "Insufficient stock";
    assert restock_stock("A100", "north", 0) == "Quantity must be a positive integer";
    assert stock_lookup("A100", "north") == "8";
    assert restock_stock("A100", "north", 2) == "10";
    assert stock_lookup("A100", "south") == "3";
    print("Inventory smoke checks passed.");
}
