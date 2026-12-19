-- Call the returned function with the Sync table, or omit it in a session that has the module.
-- For Roblox MCP, call the function with (nil, firstRow, 50) and advance firstRow by 50.
-- Each call returns an array of rows and the total row count. Write "# mm2-sync rows=N"
-- before the exported rows, using that total for N.
local buckets = {
	"Item", "Pets", "Effects", "Toys", "Radios", "Emotes", "Materials", "Perks", "NameTags", "MysteryBox", "Eggs",
}

local function encode(value)
	if value == nil then return "" end
	return (tostring(value):gsub("[^a-zA-Z0-9_.~-]", function(character)
		return string.format("%%%02X", string.byte(character))
	end))
end

return function(sync, firstRow, pageSize)
	sync = sync or require(game:GetService("ReplicatedStorage").Database.Sync)
	local items = sync.Item or sync.Weapons
	assert(type(items) == "table" and next(items) ~= nil, "MM2 weapon catalog is missing or empty")
	local lines = {}
	for _, bucket in buckets do
		local catalog = sync[bucket] or (if bucket == "Item" then sync.Weapons else nil) or {}
		local keys = {}
		for key in catalog do table.insert(keys, key) end
		table.sort(keys)
		for _, key in keys do
			local row = catalog[key]
			if type(row) ~= "table" then row = {} end
			local asset = if type(row.ItemID) == "number" then string.format("%.0f", row.ItemID) else ""
			table.insert(lines, table.concat({
				bucket, encode(key), encode(row.ItemName or row.Name or key), encode(row.ItemType or row.Type),
				encode(row.Rarity), encode(row.Year), encode(row.Event), if row.Chroma == true then "1" else "0", asset,
			}, "|"))
		end
	end
	if firstRow then
		assert(firstRow >= 1 and pageSize and pageSize >= 1, "Invalid catalog page")
		local lastRow = math.min(firstRow + pageSize - 1, #lines)
		return table.move(lines, firstRow, lastRow, 1, {}), #lines
	end
	return table.concat(lines, "\n") .. "\n"
end
