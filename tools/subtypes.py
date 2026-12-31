"""Allowed subtypes per machine type. validate.py enforces them, verify_quotes.py uses them for type corrections."""
# allowed subtypes per type (None/absent always allowed)
SUBTYPES = {"central": {"power_unit", "garage_unit", "hose", "inlet", "tool_kit", "retractable_hose"},
            "wet_dry": {"drum", "portable", "backpack", "cordless_tool", "commercial_wet_vac"},
            "robot": {"robot_vacuum", "robot_vacuum_mop"},
            "steam_mop": {"steam_mop", "steam_cleaner"},
            "floor_scrubber": {"walk_behind", "ride_on", "compact"},
            "wet_clean": {"wet_dry_hard_floor", "commercial_wet_vac", "portable_spot", "attachable_head", "carpet_extractor", "dry_carpet_cleaner"},
            "power_head": {"dry_carpet_cleaner"}, "sweeper": {"wide_area", "manual_carpet_sweeper", "vacuum_sweeper"}, "upright": {"commercial", "wide_area"},
            "carpet_cleaner": {"upright_extractor", "portable_spot", "box_extractor", "truckmount", "crb", "rotary", "roller", "power_brush", "attachment"},
            "handheld": {"mattress", "window_vac"}}
SUBTYPES["steam_mop"] |= {"handheld_steamer"}
SUBTYPES["wet_clean"] -= {"portable_spot", "carpet_extractor", "dry_carpet_cleaner"}  # carpet machines live under carpet_cleaner
