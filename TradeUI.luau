type IconName = "eye" | "fullscreen" | "x"
type IconRegistry = {
	SetProvider: (string) -> (),
	SetIcon: (ImageLabel, IconName) -> (),
}

type Counts = { [string]: number | false }

type OfferQuote = {
	value: number?,
	range: string?,
	stability: string?,
	demand: (number | string)?,
	rarity: (number | string)?,
	change: string?,
	percent: string?,
	history: string?,
}

type OfferQuotes = { [string]: OfferQuote }
type TradeValues = { day: number, offers: OfferQuotes, aliases: { [string]: string }? }

type CatalogIndex = { [string]: string | false }

type HistoryPoint = { Age: number, Value: number, Display: string, Recorded: boolean }
type AveragePoint = { Age: number, Value: number }
type QuoteDot = { Marker: Frame, Age: number, Value: string }

type CardWatch = {
	Connections: { RBXScriptConnection },
	Resolve: (GuiObject) -> string?,
	Eye: TextButton?,
	Amount: TextLabel?,
	OriginalAmountPosition: UDim2?,
	AmountOffset: UDim2?,
}

type QuoteList = {
	Grid: GuiObject,
	Resolve: (GuiObject) -> string?,
	Offer: boolean?,
	EyeInContainer: boolean?,
}

type InventoryLayout = {
	View: GuiObject,
	Page: GuiObject,
	Main: GuiObject,
	Sidebar: GuiObject,
	Content: GuiObject,
}

type InventoryEntry = {
	Key: string,
	QuoteId: string?,
	Name: string,
	Image: string,
	Count: number,
	Value: number?,
}

local IconFallbacks = {
	["eye"] = "View",
	["fullscreen"] = "⛶",
	["x"] = "×",
}

local function LoadIcons(): IconRegistry?
	local Ok, Icons = pcall(function()
		local Library = assert(loadstring(game:HttpGet("https://molto.pages.dev/source.lua")))()
		Library.SetProvider("lucide")
		return Library
	end)
	if Ok then
		return Icons
	end
	warn("TradeUI could not load Molto icons", Icons)
	return nil
end

local function SetButtonIcon(Button: TextButton, Icon: ImageLabel, Icons: IconRegistry?, Name: IconName)
	Icon.Visible = Icons ~= nil
	Button.TextScaled = Icons == nil
	Button.Text = if Icons then "" else IconFallbacks[Name]
	if Icons then
		Icons.SetIcon(Icon, Name)
	end
end

local function AddIcon(Parent: TextButton, Size: number): ImageLabel
	local Icon = Instance.new("ImageLabel")
	Icon.Name = "Icon"
	Icon.AnchorPoint = Vector2.new(0.5, 0.5)
	Icon.Position = UDim2.fromScale(0.5, 0.5)
	Icon.Size = UDim2.fromOffset(Size, Size)
	Icon.BackgroundTransparency = 1
	Icon.ZIndex = Parent.ZIndex
	Icon.Parent = Parent
	return Icon
end

local function FitTradeInventory(Pane: GuiObject, TopPadding: number?)
	local AnchorY = Pane.AnchorPoint.Y
	local GapScale = Pane.Position.Y.Scale - Pane.Size.Y.Scale * AnchorY
	local GapOffset = Pane.Position.Y.Offset - Pane.Size.Y.Offset * AnchorY - (TopPadding or 0)
	local AboveAnchor = 1 - AnchorY
	Pane.Position -= UDim2.new(0, 0, GapScale * AboveAnchor, GapOffset * AboveAnchor)
	Pane.Size += UDim2.new(0, 0, GapScale, GapOffset)
end

local function FitTradeSearch(SearchTab: GuiObject, SearchContainer: GuiObject)
	SearchTab.Size = UDim2.new(0.6, 0, SearchTab.Size.Y.Scale, SearchTab.Size.Y.Offset)
	SearchContainer.AnchorPoint = Vector2.new(0, SearchContainer.AnchorPoint.Y)
	SearchContainer.Position = UDim2.new(0.2, -3, SearchContainer.Position.Y.Scale, SearchContainer.Position.Y.Offset)
	SearchContainer.Size = UDim2.new(0.8, 0, SearchContainer.Size.Y.Scale, SearchContainer.Size.Y.Offset)
end

local SideInset = 4
local BottomInset = 6
local ButtonGap = 10
local ButtonHeight = 0.25

local function FitTradeActions(Accept: GuiObject, Decline: GuiObject, WaitLabel: TextLabel)
	assert(Accept.Parent and Accept.Parent == Decline.Parent, "Trade actions must share a parent")
	local Cooldown = WaitLabel.Parent
	assert(Cooldown and Cooldown.Parent == Accept, "Pass the title inside the Accept cooldown")

	local Size = UDim2.new(0.5, -(SideInset + ButtonGap / 2), ButtonHeight, 0)
	Accept.AnchorPoint = Vector2.new(0, 1)
	Accept.Position = UDim2.new(0, SideInset, 1, -BottomInset)
	Accept.Size = Size

	Decline.AnchorPoint = Vector2.new(1, 1)
	Decline.Position = UDim2.new(1, -SideInset, 1, -BottomInset)
	Decline.Size = Size

	for _, Name in { "AcceptCaption", "CompactWaitTitle", "WaitBanner" } do
		local Previous = Cooldown:FindFirstChild(Name)
		if Previous then
			Previous:Destroy()
		end
	end

	WaitLabel.Visible = true
	WaitLabel.AnchorPoint = Vector2.new(0.5, 0.5)
	WaitLabel.Position = UDim2.fromScale(0.5, 0.5)
	WaitLabel.Size = UDim2.new(1, -8, 0.75, 0)

	local PreviousFormatter = WaitLabel:FindFirstChild("TradeUIWaitText")
	if PreviousFormatter then
		PreviousFormatter:Destroy()
	end
	local function ShortenText()
		local Seconds = WaitLabel.Text:match("^%s*Please wait %((%d+)%) before accepting%.%s*$")
		if Seconds then
			WaitLabel.Text = "Please wait (" .. Seconds .. ")."
		end
	end
	local Formatter = Instance.new("Folder")
	Formatter.Name = "TradeUIWaitText"
	local Connection = WaitLabel:GetPropertyChangedSignal("Text"):Connect(ShortenText)
	Formatter.Destroying:Connect(function()
		Connection:Disconnect()
	end)
	Formatter.Parent = WaitLabel
	ShortenText()
end

local function FitOfferPanes(Actions: GuiObject, Yours: GuiObject, Theirs: GuiObject)
	local PaneGap = 9
	local PaneScale = Actions.Position.Y.Scale / 2
	local PaneOffset = (Actions.Position.Y.Offset - PaneGap) / 2
	Theirs.Position = UDim2.new(Theirs.Position.X.Scale, Theirs.Position.X.Offset, PaneScale, PaneOffset + PaneGap)

	for _, Offer in { Yours, Theirs } do
		Offer.Size = UDim2.new(Offer.Size.X.Scale, Offer.Size.X.Offset, PaneScale, PaneOffset)
	end
end

local function GetInventoryGrids(Inventory: GuiObject?): { GuiObject }
	local Main = Inventory and Inventory:FindFirstChild("Main")
	local Result: { GuiObject } = {}
	for _, TabName in { "Weapons", "Pets" } do
		local Tab = Main and Main:FindFirstChild(TabName)
		local Items = Tab and Tab:FindFirstChild("Items")
		local Host = Items and Items:FindFirstChild("Container")
		local Scroll = Host and Host:FindFirstChild("Current")
		local Grid = Scroll and Scroll:FindFirstChild("Container")
		if Grid and Grid:IsA("GuiObject") then
			table.insert(Result, Grid)
		end
	end
	return Result
end

local function GetCardFields(Card: Instance): (TextLabel?, ImageLabel?, TextLabel?)
	local ItemName = Card:FindFirstChild("ItemName")
	local Container = Card:FindFirstChild("Container")
	local Label = ItemName and (ItemName:FindFirstChild("Label") or ItemName:FindFirstChild("TextLabel"))
	local Icon = Container and Container:FindFirstChild("Icon")
	local Amount = Container and Container:FindFirstChild("Amount")
	return if Label and Label:IsA("TextLabel") then Label else nil,
		if Icon and Icon:IsA("ImageLabel") then Icon else nil,
		if Amount and Amount:IsA("TextLabel") then Amount else nil
end

local function GetAssetId(Value: any): string?
	if type(Value) ~= "string" and type(Value) ~= "number" then
		return nil
	end
	local Image = if type(Value) == "number" then string.format("%.0f", Value) else Value:lower()
	return Image:match("[?&]assetid=(%d+)") or Image:match("[?&]id=(%d+)")
		or Image:match("^rbxassetid://(%d+)$") or Image:match("^(%d+)$")
end

local function DisplayKey(Name: string, Chroma: boolean): string
	local Lower = Name:lower()
	local Base = Lower:match("^chroma%s+(.+)$")
	return (if Chroma or Base then "1|" else "0|") .. (Base or Lower)
end

local function AddIdentity(Index: CatalogIndex, Key: string, Id: string)
	local Current = Index[Key]
	Index[Key] = if Current == nil or Current == Id then Id else false
end

local function BuildCatalogIndex(Sync: any, Aliases: { [string]: string }?, OnlyCategory: string?): (CatalogIndex, CatalogIndex)
	local Names: CatalogIndex = {}
	local Images: CatalogIndex = {}
	for _, Category in { "Item", "Pets" } do
		if OnlyCategory and Category ~= OnlyCategory then
			continue
		end
		local Group = Sync[Category] or (if Category == "Item" then Sync.Weapons else nil)
		if type(Group) ~= "table" then
			continue
		end
		for Key, Row in Group do
			if type(Row) ~= "table" then
				continue
			end
			local Name = Row.ItemName or Row.Name or Key
			if type(Name) ~= "string" then
				continue
			end
			local GameId = Category .. ":" .. tostring(Key)
			local Id = Aliases and Aliases[GameId] or GameId
			local Display = DisplayKey(Name, Row.Chroma == true)
			AddIdentity(Names, Display, Id)
			for _, Asset in { GetAssetId(Row.Image), GetAssetId(Row.ItemID), GetAssetId(Row.TorsoID) } do
				if Asset ~= "0" then
					AddIdentity(Images, Display .. "|" .. Asset, Id)
				end
			end
		end
	end
	return Names, Images
end

local function GetChromaBadge(Card: GuiObject): GuiObject?
	local Container = Card:FindFirstChild("Container")
	local Tags = Card:FindFirstChild("Tags") or (Container and Container:FindFirstChild("Tags"))
	local Badge = Tags and Tags:FindFirstChild("Chroma")
	return if Badge and Badge:IsA("GuiObject") then Badge else nil
end

local function ResolveItem(
	Label: TextLabel?,
	Icon: ImageLabel?,
	Badge: GuiObject?,
	Names: CatalogIndex,
	Images: CatalogIndex
): string?
	if not Label or Label.Text == "" then
		return nil
	end
	local Key = DisplayKey(Label.Text, if Badge then Badge.Visible else false)
	local Asset = if Icon then GetAssetId(Icon.Image) else nil
	local Id = if Asset then Images[Key .. "|" .. Asset] else nil
	if Id == nil then
		Id = Names[Key]
	end
	return if type(Id) == "string" then Id else nil
end

local function BuildItemResolver(Sync: any, Aliases: { [string]: string }, Category: string): (GuiObject) -> string?
	local Group = Sync[Category] or (if Category == "Item" then Sync.Weapons else nil)
	local Names, Images = BuildCatalogIndex(Sync, Aliases, Category)
	return function(Card)
		if type(Group) == "table" and type(Group[Card.Name]) == "table" then
			local Id = Category .. ":" .. Card.Name
			return Aliases[Id] or Id
		end
		local Label, Icon = GetCardFields(Card)
		return ResolveItem(Label, Icon, GetChromaBadge(Card), Names, Images)
	end
end

local function ReadQuantity(Amount: TextLabel?): number?
	if not Amount then
		return nil
	end
	if not Amount.Visible or Amount.Text == "" then
		return 1
	end
	local Count = tonumber((Amount.Text:gsub(",", "")):match("^[xX]?(%d+)$"))
	return if Count and Count > 0 then Count else nil
end

local function GetProfileCount(Profile: any, Id: string): number?
	local Bucket, Key = Id:match("^([^:]+):(.+)$")
	local Section = if Bucket == "Item" then Profile.Weapons elseif Bucket == "Pets" then Profile.Pets else nil
	local Owned = if type(Section) == "table" then Section.Owned else nil
	local Count = if type(Owned) == "table" and Key then Owned[Key] else nil
	return if type(Count) == "number" and Count >= 0 then Count else nil
end

local function GetStockGrids(Inventory: GuiObject?, ResponsiveInventory: Instance?): { GuiObject }
	local Populated: GuiObject? = nil
	local MostCards = 0
	if ResponsiveInventory then
		for _, Layout in ResponsiveInventory:GetChildren() do
			local Grid = if Layout:IsA("GuiObject") then Layout:FindFirstChild("ItemsList", true) else nil
			if Grid and Grid:IsA("GuiObject") then
				local Count = #Grid:GetChildren()
				if not Populated or Count > MostCards then
					Populated, MostCards = Grid, Count
				end
			end
		end
	end
	return if Populated and MostCards > 0 then { Populated } else GetInventoryGrids(Inventory)
end

local function FilterTradeInventory(
	TradeGui: ScreenGui,
	Search: TextBox,
	Inventory: GuiObject,
	YourOffer: GuiObject,
	Names: CatalogIndex,
	Images: CatalogIndex,
	Aliases: { [string]: string },
	Profile: any,
	InventoryChanged: RemoteEvent?,
	LegacyInventory: GuiObject?,
	ResponsiveInventory: Instance?
): () -> ()
	local Queued = false
	local Stopped = false
	local Suppressed: { [GuiObject]: string } = {}
	local StartingStock: Counts = {}
	local Watching: { [Instance]: { RBXScriptConnection } } = {}
	local Connections: { RBXScriptConnection } = {}

	local function CardKey(Label: TextLabel?, Icon: ImageLabel?, Badge: GuiObject?): (string?, string?)
		local Id = ResolveItem(Label, Icon, Badge, Names, Images)
		if Id then
			return Id, Id
		end
		local Asset = if Icon then GetAssetId(Icon.Image) else nil
		if Label and Label.Text ~= "" and Asset and Asset ~= "0" then
			return Asset .. "|" .. DisplayKey(Label.Text, Badge ~= nil and Badge.Visible), nil
		end
		return nil, nil
	end

	local function OwnedCount(Id: string?): number?
		if not Id then
			return nil
		end
		local Count = GetProfileCount(Profile, Id)
		for Alias, Canonical in Aliases do
			if Canonical == Id then
				local Extra = GetProfileCount(Profile, Alias)
				if Extra ~= nil then
					Count = (Count or 0) + Extra
				end
			end
		end
		return Count
	end

	local function Restore(Card: GuiObject, Key: string)
		local Label, Icon = GetCardFields(Card)
		if Card.Parent and Label and (CardKey(Label, Icon, GetChromaBadge(Card)) or Label.Text) == Key then
			Card.Visible = true
		end
	end

	local function Schedule()
		if Stopped or Queued then
			return
		end
		Queued = true
		task.defer(function()
			if Stopped then
				return
			end
			local Seen: { [Instance]: boolean } = {}
			local function Watch(Node: Instance?, ...: string)
				if not Node then
					return
				end
				Seen[Node] = true
				if not Watching[Node] then
					local Listeners = {}
					for _, Property in { ... } do
						table.insert(Listeners, Node:GetPropertyChangedSignal(Property):Connect(Schedule))
					end
					Watching[Node] = Listeners
				end
			end

			if TradeGui.Enabled then
				local Offered: Counts = {}
				local UnknownOffer = false
				for _, Slot in YourOffer:GetChildren() do
					if not Slot:IsA("GuiObject") then
						continue
					end
					Watch(Slot, "Visible")
					local Label, Icon, Amount = GetCardFields(Slot)
					local Badge = GetChromaBadge(Slot)
					Watch(Label, "Text")
					Watch(Icon, "Image")
					Watch(Amount, "Text", "Visible")
					Watch(Badge, "Visible")
					if Slot.Visible and Label and Label.Text ~= "" then
						local Key, Id = CardKey(Label, Icon, Badge)
						if Key then
							local Count, Previous = ReadQuantity(Amount), Offered[Key]
							Offered[Key] = if Count and Previous ~= false and (Id or Previous == nil)
								then Count + (Previous or 0) else false
						else
							UnknownOffer = true
						end
					end
				end

				local FallbackOwned: Counts? = nil
				local function FallbackCount(Key: string): number?
					if not FallbackOwned then
						local Counts: Counts = {}
						for _, Grid in GetStockGrids(LegacyInventory, ResponsiveInventory) do
							for _, Card in Grid:GetChildren() do
								if Card:IsA("GuiObject") then
									local Label, Icon, Amount = GetCardFields(Card)
									local StockKey = CardKey(Label, Icon, GetChromaBadge(Card))
									if StockKey and Offered[StockKey] ~= nil then
										Counts[StockKey] = if Counts[StockKey] == nil then ReadQuantity(Amount) or false else false
									end
								end
							end
						end
						FallbackOwned = Counts
					end
					local Count = FallbackOwned[Key]
					if Count == nil then
						Count = StartingStock[Key]
					end
					return if type(Count) == "number" then Count else nil
				end

				local Query = Search.Text:lower()
				local SearchActive = Query ~= "" and not Search:IsFocused()
				local WatchCards = Query ~= "" or next(Offered) ~= nil
				local Current: { [GuiObject]: boolean } = {}
				local Unoffered: Counts = {}
				for _, Grid in GetInventoryGrids(Inventory) do
					for _, Card in Grid:GetChildren() do
						if not Card:IsA("GuiObject") then
							continue
						end
						local Label, Icon, Amount = GetCardFields(Card)
						if not Label or Label.Text == "" then
							continue
						end
						local Badge = GetChromaBadge(Card)
						local Key, Id = CardKey(Label, Icon, Badge)
						local Identity = Key or Label.Text
						local InOffer = if Key then Offered[Key] else nil
						local Owned = OwnedCount(Id)
						if Key and Owned == nil and InOffer == nil and not UnknownOffer and StartingStock[Key] == nil then
							Unoffered[Key] = if Unoffered[Key] == nil then ReadQuantity(Amount) or false else false
						end
						Current[Card] = true
						if WatchCards or Suppressed[Card] then
							Watch(Card, "Visible")
							Watch(Label, "Text")
							Watch(Icon, "Image")
							Watch(Amount, "Text", "Visible")
							Watch(Badge, "Visible")
						end
						local MatchesSearch = Label.Text:lower():find(Query, 1, true) ~= nil
						local Total = if Key and type(InOffer) == "number" then Owned or FallbackCount(Key) else nil
						local Exhausted = type(InOffer) == "number" and Total ~= nil and InOffer >= Total
						if Suppressed[Card] ~= Identity then
							Suppressed[Card] = nil
						end
						if Exhausted or (SearchActive and not MatchesSearch) then
							if Card.Visible then
								Suppressed[Card] = Identity
								Card.Visible = false
							end
						elseif Suppressed[Card] and (MatchesSearch or Card.Visible) then
							Suppressed[Card] = nil
							Card.Visible = true
						end
					end
				end
				for Key, Count in Unoffered do
					if type(Count) == "number" then
						StartingStock[Key] = Count
					end
				end
				for Card, Key in Suppressed do
					if not Current[Card] then
						Restore(Card, Key)
						Suppressed[Card] = nil
					end
				end
			else
				for Card, Key in Suppressed do
					Restore(Card, Key)
				end
				table.clear(Suppressed)
				table.clear(StartingStock)
			end

			for Node, Listeners in Watching do
				if not Seen[Node] then
					for _, Connection in Listeners do
						Connection:Disconnect()
					end
					Watching[Node] = nil
				end
			end
			Queued = false
		end)
	end

	for _, Root in { Inventory, YourOffer, LegacyInventory, ResponsiveInventory } do
		if Root then
			table.insert(Connections, Root.DescendantAdded:Connect(Schedule))
			table.insert(Connections, Root.DescendantRemoving:Connect(Schedule))
		end
	end
	table.insert(Connections, Search:GetPropertyChangedSignal("Text"):Connect(Schedule))
	table.insert(Connections, Search.FocusLost:Connect(Schedule))
	table.insert(Connections, TradeGui:GetPropertyChangedSignal("Enabled"):Connect(Schedule))
	if InventoryChanged then
		table.insert(Connections, InventoryChanged.OnClientEvent:Connect(function(Category)
			if Category == "Weapons" or Category == "Item" or Category == "Pets" then
				Schedule()
			end
		end))
	end

	local function Stop()
		Stopped = true
		for _, Connection in Connections do
			Connection:Disconnect()
		end
		for _, Listeners in Watching do
			for _, Connection in Listeners do
				Connection:Disconnect()
			end
		end
		for Card, Key in Suppressed do
			Restore(Card, Key)
		end
		table.clear(Suppressed)
		table.clear(Watching)
	end
	table.insert(Connections, Search.Destroying:Connect(Stop))
	Schedule()
	return Stop
end

local function FormatTotal(Total: number): string
	if Total > 0 and Total < 0.000001 then
		return "<0.000001"
	end
	local Whole, Fraction = string.format("%.6f", Total):match("^(%d+)(%.%d+)$")
	if not Whole or not Fraction then
		return tostring(Total)
	end
	local Grouped = Whole:reverse():gsub("(%d%d%d)", "%1,"):reverse():gsub("^,", "")
	return Grouped .. Fraction:gsub("0+$", ""):gsub("%.$", "")
end

local function ReadInventory(Profile: any, Sync: any, Values: TradeValues): (number?, number, number, { InventoryEntry })
	local Weapons = type(Profile.Weapons) == "table" and Profile.Weapons.Owned
	local Pets = type(Profile.Pets) == "table" and Profile.Pets.Owned
	if type(Weapons) ~= "table" or type(Pets) ~= "table" then
		return nil, 0, 0, {}
	end

	local Total, Priced, Unpriced = 0, 0, 0
	local Aliases = Values.aliases or {}
	local Entries: { InventoryEntry } = {}
	for Category, Owned in { Item = Weapons, Pets = Pets } do
		local Catalog = Sync[Category] or (if Category == "Item" then Sync.Weapons else nil)
		for Key, Count in Owned do
			if type(Key) ~= "string" or type(Count) ~= "number" or not (Count > 0 and Count < math.huge) then
				continue
			end
			local Id = Category .. ":" .. Key
			local QuoteId = Aliases[Id] or Id
			local Quote = Values.offers[QuoteId]
			local Price = Quote and Quote.value
			if Price ~= nil then
				Total += Price * Count
				Priced += Count
			else
				Unpriced += Count
			end
			local Data = if type(Catalog) == "table" then Catalog[Key] else nil
			local Name, Image = Key, ""
			if type(Data) == "table" then
				local Label = Data.ItemName or Data.Name
				if type(Label) == "string" and Label ~= "" then
					Name = Label
				end
				if Data.Chroma == true and not Name:lower():match("^chroma%s") then
					Name = "Chroma " .. Name
				end
				local Source = Data.Image
				if type(Source) == "string" and Source ~= "" and not Source:match("^%d+$") then
					Image = Source
				else
					local Asset = GetAssetId(Source) or GetAssetId(Data.ItemID)
					if Asset and Asset ~= "0" then
						Image = "rbxthumb://type=Asset&w=150&h=150&id=" .. Asset
					end
				end
			end
			table.insert(Entries, { Key = Id, QuoteId = QuoteId, Name = Name, Image = Image, Count = Count, Value = Price })
		end
	end
	return Total, Priced, Unpriced, Entries
end

local function GetInventoryLayouts(Inventory: GuiObject): { InventoryLayout }
	local Layouts: { InventoryLayout } = {}
	for _, Name in { "Medium", "Small" } do
		local View = Inventory:FindFirstChild(Name)
		local Container = View and View:FindFirstChild("Container")
		local Page = if Name == "Small" and Container then Container:FindFirstChild("Contents") else Container
		local Main = Page and Page:FindFirstChild("Main")
		local Sidebar = Main and Main:FindFirstChild("Equipped")
		local ItemsPane = Main and Main:FindFirstChild("Items")
		local Items = ItemsPane and ItemsPane:FindFirstChild("Items")
		local Content = (Items and Items:FindFirstChild("Container")) or ItemsPane
		if View and View:IsA("GuiObject") and Page and Page:IsA("GuiObject")
			and Main and Main:IsA("GuiObject") and Sidebar and Sidebar:IsA("GuiObject")
			and Content and Content:IsA("GuiObject") then
			table.insert(Layouts, { View = View, Page = Page, Main = Main, Sidebar = Sidebar, Content = Content })
		end
	end
	return Layouts
end

local function ValueLabel(
	Parent: GuiObject,
	Name: string,
	Text: string,
	Position: UDim2,
	Size: UDim2,
	TextFont: Font,
	MaxSize: number,
	Color: Color3,
	Alignment: Enum.TextXAlignment?
): TextLabel
	local Label = Instance.new("TextLabel")
	Label.Name, Label.Text = Name, Text
	Label.Position, Label.Size = Position, Size
	Label.BackgroundTransparency = 1
	Label.FontFace = TextFont
	Label.TextColor3 = Color
	Label.TextScaled = true
	Label.TextXAlignment = Alignment or Enum.TextXAlignment.Center
	Label.Parent = Parent
	local Limit = Instance.new("UITextSizeConstraint")
	Limit.MaxTextSize = MaxSize
	Limit.Parent = Label
	return Label
end

local function ValueButton(Name: string, Text: string, TextFont: Font, MaxSize: number?): TextButton
	local Button = Instance.new("TextButton")
	Button.Name, Button.Text = Name, Text
	Button.FontFace = TextFont
	Button.TextScaled = true
	Button.TextColor3 = Color3.fromRGB(246, 246, 246)
	Button.BackgroundColor3 = Color3.fromRGB(43, 43, 43)
	Button.BorderColor3 = Color3.fromRGB(10, 10, 10)
	Button.BorderMode = Enum.BorderMode.Inset
	local Limit = Instance.new("UITextSizeConstraint")
	Limit.MaxTextSize = MaxSize or 17
	Limit.Parent = Button
	return Button
end

local function InventoryValueReadout(
	Parent: GuiObject,
	DefaultHeading: string,
	TextFont: Font
): (Frame, (number?, number, number, number?) -> ())
	local Readout = Instance.new("Frame")
	Readout.Name = "InventoryValue"
	Readout.BackgroundColor3 = Color3.fromRGB(30, 30, 30)
	Readout.BorderColor3 = Color3.fromRGB(10, 10, 10)
	Readout.BorderMode = Enum.BorderMode.Inset
	Readout.Parent = Parent
	local Muted = Color3.fromRGB(195, 195, 195)
	local Heading = ValueLabel(Readout, "Heading", DefaultHeading,
		UDim2.fromOffset(8, 6), UDim2.new(1, -16, 0.25, -4), TextFont, 13, Muted)
	local Amount = ValueLabel(Readout, "Total", "",
		UDim2.new(0, 8, 0.25, 5), UDim2.new(1, -16, 0.5, -9), TextFont, 22, Color3.fromRGB(126, 201, 248))
	local Coverage = ValueLabel(Readout, "Coverage", "",
		UDim2.new(0, 8, 0.75, -1), UDim2.new(1, -16, 0.25, -5), TextFont, 13, Muted)
	return Readout, function(Total, Priced, Unpriced, Pending)
		local Loading = Pending or 0
		local NothingShown = Pending ~= nil and Priced + Unpriced + Loading == 0
		Heading.Text = if Unpriced > 0 or Loading > 0 then "PRICED VALUE" else DefaultHeading
		Amount.Text = if Total == nil or (Loading > 0 and Priced + Unpriced == 0) then "Loading…"
			elseif NothingShown then "—"
			else FormatTotal(Total)
		Coverage.Text = if Total == nil then "Waiting for inventory"
			elseif NothingShown then "No items shown"
			elseif Unpriced > 0 and Loading > 0 then FormatTotal(Unpriced) .. " unpriced · " .. FormatTotal(Loading) .. " loading"
			elseif Loading > 0 then FormatTotal(Loading) .. " loading"
			elseif Unpriced > 0 then FormatTotal(Unpriced) .. " unpriced"
			else FormatTotal(Priced) .. " priced copies"
	end
end

local function CreateQuoteEye(Host: GuiObject, Icons: IconRegistry?): TextButton
	local PreviousEye = Host:FindFirstChild("TradeQuoteEye")
	if PreviousEye then
		PreviousEye:Destroy()
	end
	local Button = Instance.new("TextButton")
	Button.Name = "TradeQuoteEye"
	Button.AnchorPoint = Vector2.new(1, 0)
	Button.Size = UDim2.fromOffset(22, 18)
	Button.BackgroundColor3 = Color3.fromRGB(31, 31, 31)
	Button.BackgroundTransparency = 0.18
	Button.BorderColor3 = Color3.fromRGB(10, 10, 10)
	Button.Active = true
	Button.ZIndex = 6
	SetButtonIcon(Button, AddIcon(Button, 14), Icons, "eye")
	Button.Parent = Host
	return Button
end

local VerdictColors = {
	Win = { Background = Color3.fromRGB(32, 54, 35), Text = Color3.fromRGB(170, 239, 160) },
	Fair = { Background = Color3.fromRGB(57, 48, 30), Text = Color3.fromRGB(255, 215, 129) },
	Loss = { Background = Color3.fromRGB(62, 33, 32), Text = Color3.fromRGB(255, 153, 145) },
	Neutral = { Background = Color3.fromRGB(44, 44, 44), Text = Color3.fromRGB(198, 198, 198) },
}

local function OfferVerdict(Yours: number, Theirs: number): (string, { Background: Color3, Text: Color3 })
	local Base = if Yours > 0 then Yours else Theirs
	local Tolerance = Base * (if Base > 1000 then 0.01 else 0.025)
	local Gap = Theirs - Yours
	local Epsilon = Base * 1e-12
	if Gap > Tolerance + Epsilon then
		return "Win in Value", VerdictColors.Win
	elseif Gap < -Tolerance - Epsilon then
		return "Loss in Value", VerdictColors.Loss
	end
	return "Fair in Value", VerdictColors.Fair
end

local function ShowOfferValues(
	Actions: GuiObject,
	Accept: GuiObject,
	YourOffer: GuiObject,
	TheirOffer: GuiObject,
	TextFont: Font,
	Names: CatalogIndex,
	Images: CatalogIndex,
	OfferQuotes: OfferQuotes
)
	local Previous = Actions:FindFirstChild("TradeOfferValues")
	if Previous then
		Previous:Destroy()
	end

	local TopGap, VerdictGap, ButtonGap = 4, 6, 7
	local ValueShare = 0.72
	local SummaryHeightScale = 1 - ButtonHeight
	local SummaryInsets = TopGap + VerdictGap + ButtonGap + BottomInset
	local PanelBorder = 1
	local PanelInset = SideInset + PanelBorder - Accept.BorderSizePixel
	local Panel = Instance.new("Frame")
	Panel.Name = "TradeOfferValues"
	Panel.AnchorPoint = Vector2.new(0, 1)
	Panel.Position = UDim2.new(0, PanelInset, SummaryHeightScale, -BottomInset - ButtonGap)
	Panel.Size = UDim2.new(1, -2 * PanelInset, SummaryHeightScale * ValueShare, -math.round(SummaryInsets * ValueShare))
	Panel.BackgroundColor3 = Color3.fromRGB(34, 34, 34)
	Panel.BorderColor3 = Color3.fromRGB(13, 13, 13)
	Panel.BorderSizePixel = PanelBorder
	Panel.Interactable = false
	Panel.Parent = Actions

	local Verdict = Instance.new("TextLabel")
	Verdict.Name = "ValueVerdict"
	Verdict.AnchorPoint = Vector2.new(0, 1)
	Verdict.Position = UDim2.fromOffset(0, -VerdictGap)
	Verdict.Size = UDim2.fromScale(1, (1 - ValueShare) / ValueShare)
	Verdict.BorderColor3 = Panel.BorderColor3
	Verdict.BorderSizePixel = PanelBorder
	Verdict.FontFace = TextFont
	Verdict.TextScaled = true
	Verdict.Text = "Add items to see trade breakdown"
	Verdict.BackgroundColor3 = VerdictColors.Neutral.Background
	Verdict.TextColor3 = VerdictColors.Neutral.Text
	Verdict.Parent = Panel
	local VerdictTextSize = Instance.new("UITextSizeConstraint")
	VerdictTextSize.MaxTextSize = 19
	VerdictTextSize.Parent = Verdict

	local function TextLabel(Name: string, Text: string, Right: boolean, Y: number, Height: number, MaxSize: number)
		local Label = Instance.new("TextLabel")
		Label.Name = Name
		Label.Text = Text
		Label.FontFace = TextFont
		Label.TextColor3 = Color3.fromRGB(247, 247, 247)
		Label.TextScaled = true
		Label.TextXAlignment = if Right then Enum.TextXAlignment.Right else Enum.TextXAlignment.Left
		Label.Position = if Right then UDim2.fromScale(0.5, Y) else UDim2.new(0, 7, Y, 0)
		Label.Size = UDim2.new(0.5, -7, Height, 0)
		Label.BackgroundTransparency = 1
		local Limit = Instance.new("UITextSizeConstraint")
		Limit.MaxTextSize = MaxSize
		Limit.Parent = Label
		Label.Parent = Panel
		return Label
	end

	TextLabel("YourHeading", "YOUR VALUE", false, 0.06, 0.29, 19)
	TextLabel("TheirHeading", "THEIR VALUE", true, 0.06, 0.29, 19)
	local YourValue = TextLabel("YourValue", "0", false, 0.63, 0.31, 24)
	local TheirValue = TextLabel("TheirValue", "0", true, 0.63, 0.31, 24)

	local Bar = Instance.new("Frame")
	Bar.Name = "Comparison"
	Bar.Position = UDim2.new(0, 7, 0.41, 0)
	Bar.Size = UDim2.new(1, -14, 0.14, 0)
	Bar.BackgroundColor3 = Color3.fromRGB(75, 75, 75)
	Bar.BorderColor3 = Panel.BorderColor3
	Bar.BorderSizePixel = 1
	Bar.Parent = Panel

	local function Fill(Name: string, Color: Color3, Right: boolean)
		local Segment = Instance.new("Frame")
		Segment.Name = Name
		Segment.BackgroundColor3 = Color
		Segment.BorderSizePixel = 0
		Segment.AnchorPoint = Vector2.new(if Right then 1 else 0, 0)
		Segment.Position = UDim2.fromScale(if Right then 1 else 0, 0)
		Segment.Parent = Bar
		return Segment
	end
	local Left = Fill("YourShare", Color3.fromRGB(194, 48, 43), false)
	local Right = Fill("TheirShare", Color3.fromRGB(68, 173, 79), true)
	local Midpoint = Instance.new("Frame")
	Midpoint.Name = "EqualValue"
	Midpoint.AnchorPoint = Vector2.new(0.5, 0)
	Midpoint.Position = UDim2.fromScale(0.5, 0)
	Midpoint.Size = UDim2.new(0, 2, 1, 0)
	Midpoint.BackgroundColor3 = Panel.BorderColor3
	Midpoint.BorderSizePixel = 0
	Midpoint.ZIndex = 2
	Midpoint.Parent = Bar

	local Queued = false
	local Watching: { [Instance]: { RBXScriptConnection } } = {}
	local Connections: { RBXScriptConnection } = {}
	local function Schedule()
		if Queued then
			return
		end
		Queued = true
		task.defer(function()
			Queued = false
			if not Panel.Parent then
				return
			end
			local Seen: { [Instance]: boolean } = {}
			local function Watch(Node: Instance?, ...: string)
				if not Node then
					return
				end
				Seen[Node] = true
				if Watching[Node] then
					return
				end
				local Listeners: { RBXScriptConnection } = {}
				for _, Property in { ... } do
					table.insert(Listeners, Node:GetPropertyChangedSignal(Property):Connect(Schedule))
				end
				Watching[Node] = Listeners
			end
			local function Total(Offer: GuiObject): (number, number)
				local Sum, Unpriced = 0, 0
				for _, Slot in Offer:GetChildren() do
					if not Slot:IsA("GuiObject") then
						continue
					end
					Watch(Slot, "Visible")
					if not Slot.Visible then
						continue
					end
					local Label, Icon, Amount = GetCardFields(Slot)
					local Chroma = GetChromaBadge(Slot)
					Watch(Label, "Text")
					Watch(Icon, "Image")
					Watch(Amount, "Text", "Visible")
					if Chroma then
						Watch(Chroma, "Visible")
					end
					local Id = ResolveItem(Label, Icon, Chroma, Names, Images)
					local Quote = Id and OfferQuotes[Id]
					local Count = ReadQuantity(Amount)
					if Quote and Quote.value and Count then
						Sum += Quote.value * Count
					else
						Unpriced += 1
					end
				end
				return Sum, Unpriced
			end
			local Yours, YourUnknown = Total(YourOffer)
			local Theirs, TheirUnknown = Total(TheirOffer)
			local function Display(Value: number, Unknown: number): string
				if Unknown == 0 then
					return FormatTotal(Value)
				end
				return if Value > 0 then FormatTotal(Value) .. " + unpriced" else "Unpriced"
			end
			YourValue.Text = Display(Yours, YourUnknown)
			TheirValue.Text = Display(Theirs, TheirUnknown)
			local Comparable = YourUnknown == 0 and TheirUnknown == 0 and Yours + Theirs > 0
			Left.Visible, Right.Visible = Comparable, Comparable
			local Label = if YourUnknown > 0 or TheirUnknown > 0 then "Unpriced items in trade" else "Add items to see trade breakdown"
			local Colors = VerdictColors.Neutral
			if Comparable then
				Label, Colors = OfferVerdict(Yours, Theirs)
				local Share = Yours / (Yours + Theirs)
				Left.Size = UDim2.fromScale(Share, 1)
				Right.Size = UDim2.fromScale(1 - Share, 1)
			end
			Verdict.Text = Label
			Verdict.BackgroundColor3 = Colors.Background
			Verdict.TextColor3 = Colors.Text
			for Node, Listeners in Watching do
				if not Seen[Node] then
					for _, Connection in Listeners do
						Connection:Disconnect()
					end
					Watching[Node] = nil
				end
			end
		end)
	end
	for _, Offer in { YourOffer, TheirOffer } do
		table.insert(Connections, Offer.DescendantAdded:Connect(Schedule))
		table.insert(Connections, Offer.DescendantRemoving:Connect(Schedule))
	end
	Panel.Destroying:Connect(function()
		for _, Connection in Connections do
			Connection:Disconnect()
		end
		for _, Listeners in Watching do
			for _, Connection in Listeners do
				Connection:Disconnect()
			end
		end
	end)
	Schedule()
end

local QuoteRise = Color3.fromRGB(145, 215, 83)
local QuoteFall = Color3.fromRGB(253, 113, 109)
local QuoteLevel = Color3.fromRGB(235, 235, 235)

local function DecodeQuoteHistory(Quote: OfferQuote?, AsOfDay: number): { HistoryPoint }
	local Points: { HistoryPoint } = {}
	if not Quote or not Quote.history then
		return Points
	end

	local Day = 0
	for Days, ValueText in Quote.history:gmatch("([%da-z]+)|[%da-z]+|([^|;]+)|[^;]*") do
		Day += tonumber(Days, 36) or 0
		if Day > AsOfDay then
			break
		end
		local Value = tonumber(ValueText)
		if Value and Value >= 0 then
			local Age = AsOfDay - Day
			local Point = { Age = Age, Value = Value, Display = ValueText, Recorded = true }
			local Last = Points[#Points]
			if Last and Last.Age == Age then
				Points[#Points] = Point
			else
				table.insert(Points, Point)
			end
		end
	end
	local Last = Points[#Points]
	if Last then
		local Current = Quote.value
		local Changed = Current ~= nil and Current ~= Last.Value
		if Changed or Last.Age ~= 0 then
			local Value = Current or Last.Value
			local Latest = { Age = 0, Value = Value, Display = tostring(Value), Recorded = Changed }
			if Last.Age == 0 then
				Points[#Points] = Latest
			else
				table.insert(Points, Latest)
			end
		end
	end
	return Points
end

local function MovingAverages(History: { HistoryPoint }, Span: number): { { AveragePoint } }
	local FirstAge = History[1].Age
	local Sums = { [0] = 0 }
	local QuoteIndex = 1
	for Age = FirstAge, 0, -1 do
		while QuoteIndex < #History and History[QuoteIndex + 1].Age >= Age do
			QuoteIndex += 1
		end
		local Index = FirstAge - Age + 1
		Sums[Index] = Sums[Index - 1] + History[QuoteIndex].Value
	end
	local Curves: { { AveragePoint } } = {}
	local Stride = math.max(1, math.ceil(Span / 70))
	for _, Window in { 30, 90 } do
		local Curve: { AveragePoint } = {}
		local Age = math.min(Span, FirstAge - Window + 1)
		while Age >= 0 do
			local Index = FirstAge - Age + 1
			table.insert(Curve, { Age = Age, Value = (Sums[Index] - Sums[Index - Window]) / Window })
			if Age == 0 then
				break
			end
			Age = math.max(0, Age - Stride)
		end
		table.insert(Curves, Curve)
	end
	return Curves
end

local AverageColors = { Color3.fromRGB(115, 195, 249), Color3.fromRGB(224, 172, 102) }

local function DrawQuoteHistory(
	Trace: Frame,
	Ticks: { TextLabel },
	History: { HistoryPoint },
	Lookback: number,
	Steps: boolean,
	Averages: boolean
): (boolean, { QuoteDot }, number)
	Trace:ClearAllChildren()
	for _, Tick in Ticks do
		Tick.Visible = false
	end
	local Dots: { QuoteDot } = {}
	if #History == 0 then
		return false, Dots, 0
	end
	local Span = math.max(1, if Lookback == 0 then History[1].Age else math.min(Lookback, History[1].Age))
	local Points: { HistoryPoint } = {}
	local Prior: HistoryPoint? = nil
	for _, Quote in History do
		if Quote.Age > Span then
			Prior = Quote
		else
			table.insert(Points, Quote)
		end
	end
	if Prior and (#Points == 0 or Points[1].Age < Span) then
		table.insert(Points, 1, { Age = Span, Value = Prior.Value, Display = Prior.Display, Recorded = false })
	end
	local Curves = if Averages then MovingAverages(History, Span) else {}
	local Low, High = math.huge, -math.huge
	for _, Quote in Points do
		Low, High = math.min(Low, Quote.Value), math.max(High, Quote.Value)
	end
	for _, Curve in Curves do
		for _, Average in Curve do
			Low, High = math.min(Low, Average.Value), math.max(High, Average.Value)
		end
	end

	local function Mark(Name: string, Color: Color3, Position: UDim2, Size: UDim2, Layer: number): Frame
		local Frame = Instance.new("Frame")
		Frame.Name = Name
		Frame.BackgroundColor3 = Color
		Frame.BorderSizePixel = 0
		Frame.AnchorPoint = Vector2.new(0.5, 0.5)
		Frame.Position, Frame.Size = Position, Size
		Frame.ZIndex = Layer
		Frame.Parent = Trace
		return Frame
	end
	local function Height(Value: number): number
		return if High == Low then 0.5 else 0.88 - 0.76 * (Value - Low) / (High - Low)
	end
	for I, Value in { High, (Low + High) / 2, Low } do
		if High ~= Low or I == 2 then
			local Y = Height(Value)
			local Tick = Ticks[I]
			local Compact = string.format("%.2f", Value / 1000):gsub("0+$", ""):gsub("%.$", "")
			Tick.Text = if Value >= 1000 then Compact .. "K" else FormatTotal(Value)
			Tick.Visible = true
			Mark("HistoryGuide", Color3.fromRGB(53, 53, 53), UDim2.fromScale(0.5, Y), UDim2.new(1, 0, 0, 1), 1)
		end
	end
	local Size = Trace.AbsoluteSize
	local Width, HeightPx = math.max(1, Size.X), math.max(1, Size.Y)
	local function GetXAtAge(Age: number): number
		return 1 - Age / Span
	end
	local function Segment(Name: string, Color: Color3, X: number, Y: number, NextX: number, NextY: number, Layer: number)
		local DeltaX, DeltaY = (NextX - X) * Width, (NextY - Y) * HeightPx
		if DeltaX == 0 and DeltaY == 0 then
			return
		end
		local Line = Mark(Name, Color, UDim2.fromScale((X + NextX) / 2, (Y + NextY) / 2),
			UDim2.fromOffset(math.sqrt(DeltaX * DeltaX + DeltaY * DeltaY), 2), Layer)
		Line.Rotation = math.deg(math.atan2(DeltaY, DeltaX))
	end
	local function Point(Quote: HistoryPoint, Color: Color3)
		if not Quote.Recorded then
			return
		end
		local X, Y = GetXAtAge(Quote.Age), Height(Quote.Value)
		local Dot = Mark("QuotePoint", Color, UDim2.fromScale(X, Y), UDim2.fromOffset(4, 4), 4)
		local Corner = Instance.new("UICorner")
		Corner.CornerRadius = UDim.new(1, 0)
		Corner.Parent = Dot
		table.insert(Dots, { Marker = Dot, Age = Quote.Age, Value = Quote.Display })
	end
	for I, Curve in Curves do
		for J = 2, #Curve do
			local First, Last = Curve[J - 1], Curve[J]
			Segment("AverageLine", AverageColors[I], GetXAtAge(First.Age), Height(First.Value), GetXAtAge(Last.Age), Height(Last.Value), 2)
		end
	end
	Point(Points[1], QuoteLevel)
	for I = 2, #Points do
		local First, Last = Points[I - 1], Points[I]
		local X, NextX = GetXAtAge(First.Age), GetXAtAge(Last.Age)
		local Y, NextY = Height(First.Value), Height(Last.Value)
		local Color = if Last.Value > First.Value then QuoteRise elseif Last.Value < First.Value then QuoteFall else QuoteLevel
		if Steps then
			Segment("QuoteLine", QuoteLevel, X, Y, NextX, Y, 3)
			Segment("QuoteLine", Color, NextX, Y, NextX, NextY, 3)
		else
			Segment("QuoteLine", Color, X, Y, NextX, NextY, 3)
		end
		Point(Last, Color)
	end
	return true, Dots, Span
end

local function PointInside(Position: Vector2, Gui: GuiObject): boolean
	local Origin, Size = Gui.AbsolutePosition, Gui.AbsoluteSize
	return Position.X >= Origin.X and Position.X <= Origin.X + Size.X
		and Position.Y >= Origin.Y and Position.Y <= Origin.Y + Size.Y
end

local function InHoverGap(Position: Vector2, Card: GuiObject, Tip: GuiObject): boolean
	local CardAt, TipAt = Card.AbsolutePosition, Tip.AbsolutePosition
	local CardEnd, TipEnd = CardAt + Card.AbsoluteSize, TipAt + Tip.AbsoluteSize
	local GapTop, GapBottom = if TipAt.Y < CardAt.Y then TipEnd.Y else CardEnd.Y,
		if TipAt.Y < CardAt.Y then CardAt.Y else TipAt.Y
	return Position.Y >= GapTop and Position.Y <= GapBottom
		and Position.X >= math.min(CardAt.X, TipAt.X) and Position.X <= math.max(CardEnd.X, TipEnd.X)
end

local function ShowItemQuotes(
	Screen: ScreenGui,
	LayerName: string,
	Roots: { GuiObject },
	VisibilitySources: { GuiObject },
	GetLists: () -> { QuoteList },
	TextFont: Font,
	Values: TradeValues,
	Icons: IconRegistry?
)
	local OfferQuotes, AsOfDay = Values.offers, Values.day
	local Previous = Screen:FindFirstChild(LayerName)
	if Previous then
		Previous:Destroy()
	end
	local Layer = Instance.new("Frame")
	Layer.Name = LayerName
	Layer.Size = UDim2.fromScale(1, 1)
	Layer.BackgroundTransparency = 1
	Layer.ZIndex = 100
	Layer.Parent = Screen

	local Tip = Instance.new("Frame")
	Tip.Name = "QuoteDetails"
	local TipWidth, TipHeight = 434, 174
	Tip.Size = UDim2.fromOffset(TipWidth, TipHeight)
	Tip.BackgroundColor3 = Color3.fromRGB(30, 30, 30)
	Tip.BorderColor3 = Color3.fromRGB(8, 8, 8)
	Tip.BorderSizePixel = 2
	Tip.ZIndex = 2
	Tip.Active = true
	Tip.Visible = false
	Tip.Parent = Layer

	local Details = Instance.new("Frame")
	Details.Name = "ItemDetails"
	Details.Size = UDim2.fromScale(1, 1)
	Details.BackgroundTransparency = 1
	Details.Parent = Tip

	local function Label(
		Parent: GuiObject,
		Name: string,
		Text: string,
		Position: UDim2,
		Size: UDim2,
		Color: Color3,
		Center: boolean?
	): TextLabel
		local Node = Instance.new("TextLabel")
		Node.Name = Name
		Node.Text = Text
		Node.FontFace = TextFont
		Node.TextScaled = true
		Node.TextXAlignment = if Center then Enum.TextXAlignment.Center else Enum.TextXAlignment.Left
		Node.TextColor3 = Color
		Node.BackgroundTransparency = 1
		Node.Position, Node.Size = Position, Size
		Node.Parent = Parent
		return Node
	end
	local White = Color3.fromRGB(244, 244, 244)
	local Muted = Color3.fromRGB(181, 181, 181)
	local Accent = Color3.fromRGB(126, 201, 248)
	local DetailValues: { TextLabel } = {}
	for I, Title in { "Value", "Range", "Stability" } do
		local Y = 0.23 + (I - 1) * 0.13
		Label(Details, "Field" .. I, Title, UDim2.fromScale(0.035, Y), UDim2.fromScale(0.15, 0.09), Muted)
		DetailValues[I] = Label(Details, "Value" .. I, "", UDim2.fromScale(0.19, Y), UDim2.fromScale(0.24, 0.09), White)
	end
	DetailValues[1].TextColor3 = Accent
	DetailValues[1].Size = UDim2.fromScale(0.24, 0.105)
	Label(Details, "Field4", "Demand", UDim2.fromScale(0.035, 0.62), UDim2.fromScale(0.13, 0.09), Muted)
	DetailValues[4] = Label(Details, "Value4", "", UDim2.fromScale(0.17, 0.62), UDim2.fromScale(0.05, 0.09), White)
	Label(Details, "Field5", "Rarity", UDim2.fromScale(0.25, 0.62), UDim2.fromScale(0.115, 0.09), Muted)
	DetailValues[5] = Label(Details, "Value5", "", UDim2.fromScale(0.37, 0.62), UDim2.fromScale(0.06, 0.09), White)
	Label(Details, "Field6", "Last Change in Value", UDim2.fromScale(0.035, 0.76), UDim2.fromScale(0.39, 0.09), Muted)
	DetailValues[6] = Label(Details, "Value6", "", UDim2.fromScale(0.035, 0.87), UDim2.fromScale(0.39, 0.09), White)

	local Divider = Instance.new("Frame")
	Divider.Position = UDim2.fromScale(0.445, 0.20)
	Divider.Size = UDim2.new(0, 1, 0.76, 0)
	Divider.BorderSizePixel = 0
	Divider.BackgroundColor3 = Color3.fromRGB(67, 67, 67)
	Divider.Parent = Details
	local Plot = Instance.new("Frame")
	Plot.Name = "HistoryPlot"
	Plot.Position = UDim2.fromScale(0.475, 0.21)
	Plot.Size = UDim2.fromScale(0.50, 0.68)
	Plot.BackgroundColor3 = Color3.fromRGB(21, 21, 21)
	Plot.BorderColor3 = Color3.fromRGB(9, 9, 9)
	Plot.Parent = Tip
	local Trace = Instance.new("Frame")
	Trace.Name = "HistoryTrace"
	Trace.Position = UDim2.fromScale(0.19, 0)
	Trace.Size = UDim2.fromScale(0.77, 1)
	Trace.BackgroundTransparency = 1
	Trace.Parent = Plot
	local Ticks: { TextLabel } = {}
	for I, Y in { 0.12, 0.50, 0.88 } do
		local Tick = Label(Plot, "HistoryTick" .. I, "", UDim2.fromScale(0.02, Y), UDim2.fromScale(0.145, 0.13), Muted)
		Tick.AnchorPoint = Vector2.new(0, 0.5)
		Tick.TextXAlignment = Enum.TextXAlignment.Right
		Tick.Visible = false
		Ticks[I] = Tick
	end
	local Unavailable = Label(Plot, "NoHistory", "No history available", UDim2.fromScale(0.04, 0.4), UDim2.fromScale(0.92, 0.2), Muted, true)
	local UnavailableLimit = Instance.new("UITextSizeConstraint")
	UnavailableLimit.MaxTextSize = 18
	UnavailableLimit.Parent = Unavailable
	local LeftDate = Label(Tip, "HistoryStart", "", UDim2.fromScale(0.49, 0.91), UDim2.fromScale(0.20, 0.07), Muted)
	local RightDate = Label(Tip, "HistoryEnd", "Latest quote", UDim2.fromScale(0.79, 0.91), UDim2.fromScale(0.17, 0.07), Muted)
	RightDate.TextXAlignment = Enum.TextXAlignment.Right

	local PointHint = Instance.new("Frame")
	PointHint.Name = "HistoryPointHint"
	PointHint.BackgroundColor3 = Color3.fromRGB(39, 39, 39)
	PointHint.BorderColor3 = Color3.fromRGB(9, 9, 9)
	PointHint.BorderSizePixel = 1
	PointHint.ZIndex = 5
	PointHint.Visible = false
	PointHint.Parent = Plot
	local PointDate = Label(PointHint, "QuoteDate", "", UDim2.fromScale(0.06, 0.08), UDim2.fromScale(0.88, 0.36), Muted, true)
	local PointValue = Label(PointHint, "QuoteValue", "", UDim2.fromScale(0.06, 0.51), UDim2.fromScale(0.88, 0.39), White, true)

	local CurrentHistory: { HistoryPoint } = {}
	local Lookback, Steps, Averages = 90, false, false
	local Dots: { QuoteDot } = {}
	local Highlighted: QuoteDot? = nil
	local function QuoteDate(Age: number): string
		return DateTime.fromUnixTimestamp((AsOfDay - Age) * 86400):FormatUniversalTime("D MMM YYYY", "en-us")
	end
	local function PaintGraph()
		PointHint.Visible = false
		Highlighted = nil
		local Plotted, Span
		Plotted, Dots, Span = DrawQuoteHistory(Trace, Ticks, CurrentHistory, Lookback, Steps, Averages)
		Unavailable.Visible = not Plotted
		LeftDate.Visible, RightDate.Visible = Plotted, Plotted
		LeftDate.Text = if Averages then "30-day avg" else QuoteDate(Span)
		RightDate.Text = if Averages then "90-day avg" else "Latest quote"
		LeftDate.TextColor3 = if Averages then AverageColors[1] else Muted
		RightDate.TextColor3 = if Averages then AverageColors[2] else Muted
	end
	Trace:GetPropertyChangedSignal("AbsoluteSize"):Connect(function()
		if Tip.Visible then
			PaintGraph()
		end
	end)

	local Controls = Instance.new("Frame")
	Controls.Name = "HistoryControls"
	Controls.BackgroundTransparency = 1
	Controls.Parent = Tip

	local ExpandButton = Instance.new("TextButton")
	ExpandButton.Name = "FullscreenToggle"
	ExpandButton.AnchorPoint = Vector2.new(1, 0)
	ExpandButton.BackgroundColor3 = Color3.fromRGB(53, 53, 53)
	ExpandButton.BorderColor3 = Color3.fromRGB(12, 12, 12)
	ExpandButton.Text = ""
	ExpandButton.Parent = Tip
	local ExpandIcon = AddIcon(ExpandButton, 16)

	local Expanded = false
	local PlaceAgain = false
	ExpandButton.Position = UDim2.new(1, -10, 0, 8)
	ExpandButton.Size = UDim2.fromOffset(24, 22)
	Controls.Position = UDim2.fromOffset(14, 8)
	Controls.Size = UDim2.new(1, -54, 0, 22)
	local function SetExpanded(On: boolean)
		Expanded = On
		Details.Visible = not On
		Tip:SetAttribute("Expanded", On)
		SetButtonIcon(ExpandButton, ExpandIcon, Icons, if On then "x" else "fullscreen")
		Plot.Position = UDim2.fromScale(if On then 0.035 else 0.475, 0.21)
		Plot.Size = UDim2.fromScale(if On then 0.94 else 0.50, 0.68)
		Trace.Position = UDim2.fromScale(if On then 0.105 else 0.19, 0)
		Trace.Size = UDim2.fromScale(if On then 0.87 else 0.77, 1)
		for I, Y in { 0.12, 0.50, 0.88 } do
			Ticks[I].Position = UDim2.fromScale(if On then 0.01 else 0.02, Y)
			Ticks[I].Size = UDim2.fromScale(if On then 0.08 else 0.145, 0.13)
		end
		LeftDate.Position = UDim2.fromScale(if On then 0.13 else 0.49, 0.91)
	end
	SetExpanded(false)
	ExpandButton.Activated:Connect(function()
		if Tip.Visible then
			SetExpanded(not Expanded)
		end
	end)

	local RangeButtons: { [number]: TextButton } = {}
	local StepsButton: TextButton
	local LinesButton: TextButton
	local AveragesButton: TextButton
	local function Selected(Button: TextButton, On: boolean)
		Button.BackgroundColor3 = if On then Color3.fromRGB(73, 73, 73) else Color3.fromRGB(39, 39, 39)
		Button.TextColor3 = if On then White else Muted
		Button:SetAttribute("Selected", On)
	end
	local function RepaintControls()
		for Days, Button in RangeButtons do
			Selected(Button, Days == Lookback)
		end
		Selected(StepsButton, Steps)
		Selected(LinesButton, not Steps)
		Selected(AveragesButton, Averages)
		PaintGraph()
	end
	local function ChartButton(Name: string, Text: string, X: number, Width: number, Activate: () -> ()): TextButton
		local Button = Instance.new("TextButton")
		Button.Name, Button.Text = Name, Text
		Button.FontFace = TextFont
		Button.TextScaled = true
		Button.AutoButtonColor = false
		Button.BorderColor3 = Color3.fromRGB(12, 12, 12)
		Button.Position = UDim2.fromScale(X, 0)
		Button.Size = UDim2.new(Width, -4, 1, 0)
		local Limit = Instance.new("UITextSizeConstraint")
		Limit.MaxTextSize = 14
		Limit.Parent = Button
		Button.Activated:Connect(Activate)
		Button.Parent = Controls
		return Button
	end
	for I, Range in { { "1M", 30 }, { "3M", 90 }, { "1Y", 365 }, { "3Y", 1095 }, { "All", 0 } } do
		local Caption, Days = Range[1] :: string, Range[2] :: number
		RangeButtons[Days] = ChartButton("Range" .. Caption, Caption, (I - 1) * 0.085, 0.085, function()
			Lookback = Days
			RepaintControls()
		end)
	end
	StepsButton = ChartButton("Steps", "Steps", 0.54, 0.13, function()
		Steps = true
		RepaintControls()
	end)
	LinesButton = ChartButton("Lines", "Lines", 0.67, 0.13, function()
		Steps = false
		RepaintControls()
	end)
	AveragesButton = ChartButton("Averages", "Averages", 0.80, 0.20, function()
		Averages = not Averages
		RepaintControls()
	end)
	RepaintControls()

	local function HighlightPoint(Pointer: Vector2)
		local Closest: QuoteDot? = nil
		local Distance = math.huge
		local VerticalDistance = math.huge
		if PointInside(Pointer, Trace) then
			for _, Dot in Dots do
				local Center = Dot.Marker.AbsolutePosition + Dot.Marker.AbsoluteSize / 2
				local OffsetX = math.abs(Center.X - Pointer.X)
				local OffsetY = math.abs(Center.Y - Pointer.Y)
				if OffsetX < Distance or (OffsetX == Distance and OffsetY < VerticalDistance) then
					Closest, Distance, VerticalDistance = Dot, OffsetX, OffsetY
				end
			end
		end
		if not Closest then
			PointHint.Visible = false
			Highlighted = nil
			return
		end
		if Closest ~= Highlighted then
			Highlighted = Closest
			PointDate.Text = QuoteDate(Closest.Age)
			local Whole, Decimal = Closest.Value:match("^(%d+)(%.?%d*)$")
			PointValue.Text = if Whole and Decimal then FormatTotal(tonumber(Whole) or 0) .. Decimal else Closest.Value
		end
		local Marker = Closest.Marker
		local LocalPoint = Marker.AbsolutePosition + Marker.AbsoluteSize / 2 - Plot.AbsolutePosition
		local Width, Height = math.min(116, math.max(1, Plot.AbsoluteSize.X - 8)), 36
		local X = math.clamp(LocalPoint.X - Width / 2, 4, math.max(4, Plot.AbsoluteSize.X - Width - 4))
		local Above = LocalPoint.Y - Height - 7
		local Y = if Above >= 4 then Above else LocalPoint.Y + 7
		PointHint.Size = UDim2.fromOffset(Width, Height)
		PointHint.Position = UDim2.fromOffset(X, math.clamp(Y, 4, math.max(4, Plot.AbsoluteSize.Y - Height - 4)))
		PointHint.Visible = true
	end

	local function Render(Id: string?)
		local Quote = Id and OfferQuotes[Id]
		local Change = Quote and Quote.change
		if Change and Quote and Quote.percent then
			Change ..= " (" .. Quote.percent .. ")"
		end
		DetailValues[1].Text = if Quote and Quote.value then FormatTotal(Quote.value) else "Unpriced"
		DetailValues[2].Text = if Quote and Quote.range then Quote.range else "—"
		DetailValues[3].Text = if Quote and Quote.stability then Quote.stability else "—"
		DetailValues[4].Text = if Quote and Quote.demand then tostring(Quote.demand) else "—"
		DetailValues[5].Text = if Quote and Quote.rarity then tostring(Quote.rarity) else "—"
		DetailValues[6].Text = Change or "—"
		DetailValues[6].TextColor3 = if Change and Change:sub(1, 1) == "+" then QuoteRise
			elseif Change and Change:sub(1, 1) == "-" then QuoteFall else White
		CurrentHistory = DecodeQuoteHistory(Quote, AsOfDay)
		PaintGraph()
	end

	local function IsVisible(Card: GuiObject): boolean
		local Cursor: Instance? = Card
		while Cursor and Cursor ~= Screen do
			if Cursor:IsA("GuiObject") and not Cursor.Visible then
				return false
			end
			Cursor = Cursor.Parent
		end
		return Cursor == Screen and Screen.Enabled
	end

	local Hovered: GuiObject? = nil
	local Pinned = false
	local Generation = 0
	local Following: RBXScriptConnection? = nil
	local Input = game:GetService("UserInputService")
	local GuiService = game:GetService("GuiService")
	local function CursorPosition(): Vector2
		local Inset = GuiService:GetGuiInset()
		return Input:GetMouseLocation() - Inset
	end
	local function Hide()
		Generation += 1
		Hovered = nil
		Pinned = false
		Tip.Visible = false
		PointHint.Visible = false
		Highlighted = nil
		if Expanded and Layer.Parent then
			SetExpanded(false)
		end
		if Following then
			Following:Disconnect()
			Following = nil
		end
	end

	local function Start(Card: GuiObject, Resolve: (GuiObject) -> string?, FromEye: boolean?)
		if Tip.Visible and Hovered then
			if FromEye then
				if Hovered == Card then
					Hide()
					return
				end
			else
				local Cursor = CursorPosition()
				if Hovered == Card or PointInside(Cursor, Tip) or InHoverGap(Cursor, Hovered, Tip) then
					return
				end
			end
		end
		Hide()
		Hovered = Card
		Pinned = FromEye == true
		PlaceAgain = true
		local Expected = Generation
		task.delay(if FromEye then 0 else 0.45, function()
			if Generation ~= Expected or not Layer.Parent or not IsVisible(Card) then
				return
			end
			local ShownId = Resolve(Card)
			Render(ShownId)
			local LastInside = os.clock()
			local function Position()
				if not Layer.Parent or not IsVisible(Card) then
					Hide()
					return
				end
				local Cursor = CursorPosition()
				local CurrentId = Resolve(Card)
				if CurrentId ~= ShownId then
					ShownId = CurrentId
					Render(CurrentId)
				end
				if PlaceAgain then
					LastInside = os.clock()
				end
				if PlaceAgain or (not Pinned and not PointInside(Cursor, Tip)) then
					local Bounds = Layer.AbsoluteSize
					local Width = math.min(TipWidth, math.max(1, Bounds.X - 16))
					local Height = math.min(TipHeight, math.max(1, Bounds.Y - 16))
					local At = Card.AbsolutePosition - Layer.AbsolutePosition
					local X = math.clamp(At.X + (Card.AbsoluteSize.X - Width) / 2, 8, math.max(8, Bounds.X - Width - 8))
					local Above = At.Y - Height - 8
					local Y = if Above >= 8 then Above else At.Y + Card.AbsoluteSize.Y + 8
					Tip.Size = UDim2.fromOffset(Width, Height)
					Tip.Position = UDim2.fromOffset(X, math.clamp(Y, 8, math.max(8, Bounds.Y - Height - 8)))
					PlaceAgain = false
				end
				if not Pinned then
					if PointInside(Cursor, Card) or PointInside(Cursor, Tip) or InHoverGap(Cursor, Card, Tip) then
						LastInside = os.clock()
					elseif os.clock() - LastInside > 0.25 then
						Hide()
						return
					end
				end
				HighlightPoint(Cursor)
			end
			Tip.Visible = true
			Position()
			if Hovered == Card then
				Following = game:GetService("RunService").RenderStepped:Connect(Position)
			end
		end)
	end

	local Watching: { [GuiObject]: CardWatch } = {}
	local function UnbindCard(Watch: CardWatch)
		for _, Connection in Watch.Connections do
			Connection:Disconnect()
		end
		if Watch.Eye then
			Watch.Eye:Destroy()
		end
		local Amount, Original, Offset = Watch.Amount, Watch.OriginalAmountPosition, Watch.AmountOffset
		if Amount and Original and Offset and Amount.Position == Original + Offset then
			Amount.Position = Original
		end
	end
	local Connections: { RBXScriptConnection } = {}
	local Queued = false
	local function Bind()
		if Queued then
			return
		end
		Queued = true
		task.defer(function()
			Queued = false
			if not Layer.Parent then
				return
			end
			local Seen: { [GuiObject]: boolean } = {}
			for _, List in GetLists() do
				for _, Card in List.Grid:GetChildren() do
					if not Card:IsA("GuiObject") or not GetCardFields(Card) then
						continue
					end
					Seen[Card] = true
					local Watch = Watching[Card]
					if Watch and Watch.Resolve ~= List.Resolve then
						if Hovered == Card then
							Hide()
						end
						UnbindCard(Watch)
						Watching[Card] = nil
					end
					if not Watching[Card] then
						local Resolve = List.Resolve
						if List.Offer then
							Watching[Card] = { Resolve = Resolve, Connections = {
								Card.MouseEnter:Connect(function()
									Start(Card, Resolve)
								end),
								Card.MouseLeave:Connect(function()
									if Hovered == Card and not Tip.Visible then
										Hide()
									end
								end),
							} }
						else
							local Host = if List.EyeInContainer then Card:FindFirstChild("Container") else Card
							if not Host or not Host:IsA("GuiObject") then
								continue
							end
							local Eye = CreateQuoteEye(Host, Icons)
							Eye.Position = if List.EyeInContainer then UDim2.new(1, -4, 0, 3) else UDim2.new(1, -5, 0, 5)
							local _, _, Amount = GetCardFields(Card)
							local Original = if Amount then Amount.Position else nil
							local AmountOffset = UDim2.fromOffset(if List.EyeInContainer then 0 else 2, 20)
							if Amount then
								Amount.Position += AmountOffset
							end
							Watching[Card] = {
								Resolve = Resolve,
								Eye = Eye,
								Amount = Amount,
								OriginalAmountPosition = Original,
								AmountOffset = AmountOffset,
								Connections = { Eye.Activated:Connect(function()
									Start(Card, Resolve, true)
								end) },
							}
						end
					end
				end
			end
			for Card, Watch in Watching do
				if not Seen[Card] then
					if Hovered == Card then
						Hide()
					end
					UnbindCard(Watch)
					Watching[Card] = nil
				end
			end
		end)
	end
	for _, Root in Roots do
		table.insert(Connections, Root.DescendantAdded:Connect(Bind))
		table.insert(Connections, Root.DescendantRemoving:Connect(Bind))
	end
	for _, Source in VisibilitySources do
		table.insert(Connections, Source:GetPropertyChangedSignal("Visible"):Connect(Bind))
	end
	table.insert(Connections, Layer:GetPropertyChangedSignal("AbsoluteSize"):Connect(function()
		PlaceAgain = true
	end))
	table.insert(Connections, Input.InputBegan:Connect(function(Stroke)
		if not Pinned or not Tip.Visible or not Hovered then
			return
		end
		if Stroke.UserInputType ~= Enum.UserInputType.MouseButton1 and Stroke.UserInputType ~= Enum.UserInputType.Touch then
			return
		end
		local Pointer = Vector2.new(Stroke.Position.X, Stroke.Position.Y)
		if not PointInside(Pointer, Tip) and not PointInside(Pointer, Hovered) then
			Hide()
		end
	end))
	table.insert(Connections, Screen:GetPropertyChangedSignal("Enabled"):Connect(Hide))
	Layer.Destroying:Connect(function()
		Hide()
		for _, Connection in Connections do
			Connection:Disconnect()
		end
		for _, Watch in Watching do
			UnbindCard(Watch)
		end
	end)
	Bind()
	return Start
end

local function PlaceOverlay(Panel: GuiObject, Layer: GuiObject, Position: Vector2, Size: Vector2)
	local At = Position - Layer.AbsolutePosition
	local Width, Height = math.max(1, Layer.AbsoluteSize.X), math.max(1, Layer.AbsoluteSize.Y)
	Panel.Position = UDim2.fromScale(At.X / Width, At.Y / Height)
	Panel.Size = UDim2.fromScale(Size.X / Width, Size.Y / Height)
end

local function CreateInventorySummary(
	Layer: GuiObject,
	TextFont: Font,
	Icons: IconRegistry?,
	OpenQuote: (GuiObject, (GuiObject) -> string?, boolean?) -> ()
): (Frame, TextButton, (boolean, { InventoryEntry }, boolean?) -> ())
	local White = Color3.fromRGB(246, 246, 246)
	local Muted = Color3.fromRGB(177, 177, 177)
	local Right = Enum.TextXAlignment.Right
	local Panel = Instance.new("Frame")
	Panel.Name = "InventorySummary"
	Panel.BackgroundColor3 = Color3.fromRGB(30, 30, 30)
	Panel.BorderColor3 = Color3.fromRGB(9, 9, 9)
	Panel.BorderSizePixel = 2
	Panel.BorderMode = Enum.BorderMode.Inset
	Panel.Active = true
	Panel.Visible = false
	Panel.ZIndex = 10
	Panel.Parent = Layer

	ValueLabel(Panel, "Title", "Inventory Summary", UDim2.fromOffset(14, 8), UDim2.new(1, -60, 0, 27),
		TextFont, 22, White, Enum.TextXAlignment.Left)
	local Close = ValueButton("Close", "", TextFont)
	Close.AnchorPoint = Vector2.new(1, 0)
	Close.Position = UDim2.new(1, -10, 0, 8)
	Close.Size = UDim2.fromOffset(26, 26)
	SetButtonIcon(Close, AddIcon(Close, 16), Icons, "x")
	Close.Parent = Panel

	local Columns = Instance.new("Frame")
	Columns.Name = "Columns"
	Columns.BackgroundTransparency = 1
	Columns.Position = UDim2.fromOffset(12, 41)
	Columns.Size = UDim2.new(1, -32, 0, 20)
	Columns.Parent = Panel
	local CountPosition, CountSize = UDim2.fromScale(0.57, 0), UDim2.fromScale(0.14, 1)
	local ValuePosition, ValueSize = UDim2.fromScale(0.73, 0), UDim2.new(0.27, -43, 1, 0)
	local function SortButton(Name: string, Text: string, Position: UDim2, Size: UDim2): TextButton
		local Button = ValueButton(Name, Text, TextFont, 12)
		Button.Position, Button.Size = Position, Size
		local Padding = Instance.new("UIPadding")
		Padding.PaddingLeft, Padding.PaddingRight = UDim.new(0, 3), UDim.new(0, 3)
		Padding.Parent = Button
		Button.Parent = Columns
		return Button
	end
	local QuantityButton = SortButton("Quantity", "QTY", CountPosition, CountSize)
	local EachButton = SortButton("Each", "EACH", ValuePosition, ValueSize)

	local List = Instance.new("ScrollingFrame")
	List.Name = "Items"
	List.Position = UDim2.fromOffset(12, 65)
	List.Size = UDim2.new(1, -24, 1, -77)
	List.BackgroundColor3 = Color3.fromRGB(23, 23, 23)
	List.BorderSizePixel = 0
	List.ScrollBarThickness = 5
	List.ScrollBarImageColor3 = Color3.fromRGB(155, 155, 155)
	List.CanvasSize = UDim2.fromOffset(0, 0)
	List.ScrollingDirection = Enum.ScrollingDirection.Y
	List.Parent = Panel
	local RowHeight, RowGap = 38, 2
	local Rows = Instance.new("UIListLayout")
	Rows.SortOrder = Enum.SortOrder.LayoutOrder
	Rows.Padding = UDim.new(0, RowGap)
	Rows.Parent = List

	local Empty = ValueLabel(Panel, "Empty", "", UDim2.fromScale(0.1, 0.46), UDim2.fromScale(0.8, 0.12),
		TextFont, 17, Muted)
	local SortColumn: "Quantity" | "Each" = "Each"
	local Descending = true
	local Displayed: { InventoryEntry } = {}
	local ItemRows: { [string]: Frame } = {}
	local function UpdateHeaders()
		local Arrow = if Descending then " ↓" else " ↑"
		for Column, Button in { Quantity = QuantityButton, Each = EachButton } do
			local Selected = Column == SortColumn
			local Caption = if Column == "Each" then "EACH" else "QTY"
			Button.Text = Caption .. (if Selected then Arrow else "")
			Button.TextColor3 = if Selected then White else Muted
			Button.BackgroundColor3 = if Selected then Color3.fromRGB(58, 58, 58) else Color3.fromRGB(40, 40, 40)
		end
	end
	local function OrderRows()
		table.sort(Displayed, function(A, B)
			if SortColumn == "Quantity" and A.Count ~= B.Count then
				return if Descending then A.Count > B.Count else A.Count < B.Count
			end
			local ValueA, ValueB = A.Value, B.Value
			if ValueA ~= ValueB then
				if ValueA == nil or ValueB == nil then
					return ValueA ~= nil
				end
				return if SortColumn == "Each" and not Descending then ValueA < ValueB else ValueA > ValueB
			end
			local NameA, NameB = A.Name:lower(), B.Name:lower()
			return if NameA == NameB then A.Key < B.Key else NameA < NameB
		end)
		for Rank, Entry in Displayed do
			local Row = ItemRows[Entry.Key]
			Row.LayoutOrder = Rank
			Row.BackgroundColor3 = if Rank % 2 == 1 then Color3.fromRGB(37, 37, 37) else Color3.fromRGB(33, 33, 33)
		end
	end
	local function SelectSort(Column: "Quantity" | "Each")
		Descending = if Column == SortColumn then not Descending else true
		SortColumn = Column
		UpdateHeaders()
		OrderRows()
		List.CanvasPosition = Vector2.zero
	end
	QuantityButton.Activated:Connect(function()
		SelectSort("Quantity")
	end)
	EachButton.Activated:Connect(function()
		SelectSort("Each")
	end)
	UpdateHeaders()

	local function Render(Loaded: boolean, Entries: { InventoryEntry }, ResetScroll: boolean?)
		local ScrollPosition = if ResetScroll then Vector2.zero else List.CanvasPosition
		for _, Row in ItemRows do
			Row:Destroy()
		end
		table.clear(ItemRows)
		Displayed = Entries
		Empty.Visible = #Entries == 0
		Empty.Text = if Loaded then "No items to show" else "Loading inventory…"
		for _, Entry in Entries do
			local Row = Instance.new("Frame")
			Row.Name = Entry.Key
			Row.Size = UDim2.new(1, -8, 0, RowHeight)
			Row.BorderSizePixel = 0

			local ItemIcon = Instance.new("ImageLabel")
			ItemIcon.Name = "ItemIcon"
			ItemIcon.Position = UDim2.fromOffset(8, 4)
			ItemIcon.Size = UDim2.fromOffset(30, 30)
			ItemIcon.BackgroundTransparency = 1
			ItemIcon.ScaleType = Enum.ScaleType.Fit
			ItemIcon.Image = Entry.Image
			ItemIcon.Parent = Row
			ValueLabel(Row, "ItemName", Entry.Name, UDim2.fromOffset(47, 0), UDim2.new(0.57, -53, 1, 0),
				TextFont, 17, White, Enum.TextXAlignment.Left)
			ValueLabel(Row, "Quantity", "×" .. FormatTotal(Entry.Count), CountPosition, CountSize, TextFont, 16, White, Right)
			ValueLabel(Row, "Each", if Entry.Value ~= nil then FormatTotal(Entry.Value) else "Unpriced",
				ValuePosition, ValueSize, TextFont, 16, if Entry.Value ~= nil then White else Muted, Right)
			local Eye = CreateQuoteEye(Row, Icons)
			Eye.Position = UDim2.new(1, -7, 0, 7)
			Eye.Size = UDim2.fromOffset(27, 24)
			Eye.Activated:Connect(function()
				OpenQuote(Row, function()
					return Entry.QuoteId
				end, true)
			end)
			ItemRows[Entry.Key] = Row
		end
		OrderRows()
		for _, Row in ItemRows do
			Row.Parent = List
		end
		List.CanvasSize = UDim2.fromOffset(0, math.max(0, #Entries * (RowHeight + RowGap) - RowGap))
		List.CanvasPosition = ScrollPosition
	end
	return Panel, Close, Render
end

local function ShowInventoryValues(
	Screen: ScreenGui,
	Inventory: GuiObject,
	WeaponId: (GuiObject) -> string?,
	PetId: (GuiObject) -> string?,
	TextFont: Font,
	Profile: any,
	Sync: any,
	InventoryChanged: RemoteEvent?,
	Values: TradeValues,
	Icons: IconRegistry?
): boolean
	local Layouts = GetInventoryLayouts(Inventory)
	if #Layouts == 0 then
		return false
	end

	local Previous = Screen:FindFirstChild("InventoryScanOverlay")
	if Previous then
		Previous:Destroy()
	end
	local ScanLayer = Instance.new("Frame")
	ScanLayer.Name = "InventoryScanOverlay"
	ScanLayer.Size = UDim2.fromScale(1, 1)
	ScanLayer.BackgroundTransparency = 1
	ScanLayer.ZIndex = 99
	ScanLayer.Parent = Screen

	local VisibilitySources: { GuiObject } = { Inventory }
	for _, Layout in Layouts do
		table.insert(VisibilitySources, Layout.View)
		table.insert(VisibilitySources, Layout.Page)
		for _, Name in { "Weapons", "Pets" } do
			local Category = Layout.Sidebar:FindFirstChild(Name)
			if Category and Category:IsA("GuiObject") then
				table.insert(VisibilitySources, Category)
			end
		end
	end

	local function GetLists(): { QuoteList }
		local Lists: { QuoteList } = {}
		for _, Layout in Layouts do
			if not Inventory.Visible or not Layout.View.Visible or not Layout.Page.Visible then
				continue
			end
			local Grid = Layout.Main:FindFirstChild("ItemsList", true)
			if not Grid or not Grid:IsA("GuiObject") then
				continue
			end
			local Weapons = Layout.Sidebar:FindFirstChild("Weapons")
			local Pets = Layout.Sidebar:FindFirstChild("Pets")
			if Weapons and Weapons:IsA("GuiObject") and Weapons.Visible then
				table.insert(Lists, { Grid = Grid, Resolve = WeaponId, EyeInContainer = true })
			elseif Pets and Pets:IsA("GuiObject") and Pets.Visible then
				table.insert(Lists, { Grid = Grid, Resolve = PetId, EyeInContainer = true })
			end
		end
		return Lists
	end

	local OpenQuote = ShowItemQuotes(Screen, "InventoryQuoteHover", { Inventory }, VisibilitySources, GetLists, TextFont, Values, Icons)
	local Summary, Close, Render = CreateInventorySummary(ScanLayer, TextFont, Icons, OpenQuote)
	local Footers = {}
	for _, Layout in Layouts do
		local Footer = Instance.new("Frame")
		Footer.Name = Layout.View.Name .. "InventoryFooter"
		Footer.BackgroundTransparency = 1
		Footer.Parent = ScanLayer
		local Readout, Update = InventoryValueReadout(Footer, "INVENTORY VALUE", TextFont)
		local Button = ValueButton("Summary", "Summary", TextFont)
		Button.AnchorPoint = Vector2.new(0, 1)
		Button.Position = UDim2.fromScale(0, 1)
		Button.Parent = Footer
		table.insert(Footers, { Layout = Layout, Frame = Footer, Readout = Readout, Button = Button, Update = Update })
	end

	local function Refresh(ResetScroll: boolean?)
		local Total, Priced, Unpriced, Entries = ReadInventory(Profile, Sync, Values)
		for _, Footer in Footers do
			Footer.Update(Total, Priced, Unpriced)
		end
		if Summary.Visible then
			Render(Total ~= nil, Entries, ResetScroll)
		end
	end
	local function Align()
		local Active: InventoryLayout? = nil
		for _, Footer in Footers do
			local Layout = Footer.Layout
			local At = Layout.Sidebar.AbsolutePosition
			local Size = Layout.Sidebar.AbsoluteSize
			local Height = math.min(94, math.max(1, math.floor(Size.Y * 0.18)))
			local ButtonHeight = math.min(30, math.max(1, math.floor(Height * 0.34)))
			PlaceOverlay(Footer.Frame, ScanLayer, At + Vector2.new(10, Size.Y - Height - 10), Vector2.new(math.max(1, Size.X - 20), Height))
			Footer.Button.Size = UDim2.new(1, 0, 0, ButtonHeight)
			Footer.Readout.Size = UDim2.new(1, 0, 0, math.max(1, Height - ButtonHeight - 6))
			Footer.Frame.Visible = Screen.Enabled and Inventory.Visible and Layout.View.Visible
				and Layout.Page.Visible and Layout.Sidebar.Visible
			if Footer.Frame.Visible then
				Active = Layout
			end
		end
		if not Active then
			Summary.Visible = false
			return
		end
		PlaceOverlay(Summary, ScanLayer, Active.Content.AbsolutePosition, Active.Content.AbsoluteSize)
	end
	local function RefreshOnVisibility()
		Align()
		if Inventory.Visible and Screen.Enabled then
			Refresh()
		end
	end
	local Connections = {
		Inventory:GetPropertyChangedSignal("Visible"):Connect(RefreshOnVisibility),
		Screen:GetPropertyChangedSignal("Enabled"):Connect(RefreshOnVisibility),
		ScanLayer:GetPropertyChangedSignal("AbsolutePosition"):Connect(Align),
		ScanLayer:GetPropertyChangedSignal("AbsoluteSize"):Connect(Align),
	}
	for _, Footer in Footers do
		local Layout = Footer.Layout
		Footer.Button.Activated:Connect(function()
			Summary.Visible = not Summary.Visible
			if Summary.Visible then
				Refresh(true)
			end
		end)
		for _, Node in { Layout.View, Layout.Page } do
			table.insert(Connections, Node:GetPropertyChangedSignal("Visible"):Connect(RefreshOnVisibility))
		end
		table.insert(Connections, Layout.Sidebar:GetPropertyChangedSignal("Visible"):Connect(Align))
		for _, Node in { Layout.Content, Layout.Sidebar } do
			table.insert(Connections, Node:GetPropertyChangedSignal("AbsolutePosition"):Connect(Align))
			table.insert(Connections, Node:GetPropertyChangedSignal("AbsoluteSize"):Connect(Align))
		end
	end
	Close.Activated:Connect(function()
		Summary.Visible = false
	end)
	if InventoryChanged then
		table.insert(Connections, InventoryChanged.OnClientEvent:Connect(function(Category)
			if Inventory.Visible and (Category == "Weapons" or Category == "Item" or Category == "Pets") then
				task.defer(function()
					if ScanLayer.Parent then
						Refresh()
					end
				end)
			end
		end))
	end
	ScanLayer.Destroying:Connect(function()
		for _, Connection in Connections do
			Connection:Disconnect()
		end
	end)
	Align()
	Refresh()
	return true
end

local function ReadProfileInventory(
	Main: GuiObject,
	WeaponId: (GuiObject) -> string?,
	PetId: (GuiObject) -> string?,
	Quotes: OfferQuotes
): (number, number, number, number, { InventoryEntry })
	local Total, Priced, Unpriced, Pending = 0, 0, 0, 0
	local Entries: { InventoryEntry } = {}
	local ByKey: { [string]: InventoryEntry } = {}
	for _, Shelf in {
		{ Name = "Weapons", Pages = { "Current", "Classic", "Holiday" }, Resolve = WeaponId },
		{ Name = "Pets", Pages = { "Current" }, Resolve = PetId },
	} do
		local Category = Main:FindFirstChild(Shelf.Name)
		local Items = Category and Category:FindFirstChild("Items")
		local Container = Items and Items:FindFirstChild("Container")
		for _, Name in Shelf.Pages do
			local Scroll = Container and Container:FindFirstChild(Name)
			if not Scroll or not Scroll:IsA("ScrollingFrame") then
				Pending += 1
				continue
			end
			for _, Card in Scroll:GetDescendants() do
				if not Card:IsA("GuiObject") or not Card.Visible then
					continue
				end
				local Label, Icon, Amount = GetCardFields(Card)
				if not Label or not Label.Visible then
					continue
				end
				local Text = Label.Text:lower()
				if Text == "default knife" or Text == "default gun" then
					continue
				end
				local Count = ReadQuantity(Amount)
				if Text == "" or Text:match("^loading%.") or not Count then
					Pending += 1
					continue
				end
				local Id = Shelf.Resolve(Card)
				local Quote = Id and Quotes[Id]
				local Price = Quote and Quote.value
				if Price ~= nil then
					Total += Price * Count
					Priced += Count
				else
					Unpriced += Count
				end
				local Name = Label.Text
				local Badge = GetChromaBadge(Card)
				if Badge and Badge.Visible and not Text:match("^chroma%s") then
					Name = "Chroma " .. Name
				end
				local Image = if Icon then Icon.Image else ""
				local Key = Shelf.Name .. ":" .. Card.Name .. "|" .. Name .. "|" .. (GetAssetId(Image) or Image)
				local Existing = ByKey[Key]
				if Existing then
					Existing.Count += Count
				else
					local Entry = { Key = Key, QuoteId = Id, Name = Name, Image = Image, Count = Count, Value = Price }
					ByKey[Key] = Entry
					table.insert(Entries, Entry)
				end
			end
		end
	end
	return Total, Priced, Unpriced, Pending, Entries
end

local function ShowProfileScan(
	Screen: ScreenGui,
	View: GuiObject,
	WeaponId: (GuiObject) -> string?,
	PetId: (GuiObject) -> string?,
	Values: TradeValues,
	TextFont: Font,
	Icons: IconRegistry?
): boolean
	local Main = View:FindFirstChild("Main")
	if not Main or not Main:IsA("GuiObject") then
		return false
	end
	local Weapons = Main:FindFirstChild("Weapons")
	if not Weapons or not Weapons:IsA("GuiObject") then
		return false
	end
	local Title = Weapons:FindFirstChild("Title")
	local Items = Weapons:FindFirstChild("Items")
	local Grid = Items and Items:FindFirstChild("Background")
	if not Title or not Title:IsA("GuiObject") or not Items or not Items:IsA("GuiObject")
		or not Grid or not Grid:IsA("GuiObject") then
		return false
	end
	local Username = Title:FindFirstChild("Username")
	local OriginalNameSize = if Username and Username:IsA("GuiObject") then Username.Size else nil
	local Previous = Screen:FindFirstChild("ProfileScanOverlay")
	if Previous then
		local Original = Previous:GetAttribute("OriginalTitleSize")
		if OriginalNameSize and typeof(Original) == "UDim2" then
			OriginalNameSize = Original
		end
		local OriginalPosition = Previous:GetAttribute("OriginalItemsPosition")
		local OriginalSize = Previous:GetAttribute("OriginalItemsSize")
		if typeof(OriginalPosition) == "UDim2" and typeof(OriginalSize) == "UDim2" then
			Items.Position, Items.Size = OriginalPosition, OriginalSize
		end
		Previous:Destroy()
	end
	local Layer = Instance.new("Frame")
	Layer.Name = "ProfileScanOverlay"
	Layer.Size = UDim2.fromScale(1, 1)
	Layer.BackgroundTransparency = 1
	Layer.ZIndex = 99
	Layer:SetAttribute("OriginalTitleSize", OriginalNameSize)
	Layer.Parent = Screen

	local OpenQuote = ShowItemQuotes(Screen, "ProfileQuoteHover", {}, {}, function()
		return {}
	end, TextFont, Values, Icons)
	local Summary, CloseSummary, Render = CreateInventorySummary(Layer, TextFont, Icons, OpenQuote)
	Summary.Name = "ProfileInventorySummary"
	local ScanButton = ValueButton("ProfileValueScan", "Scan Value", TextFont)
	local SummaryButton = ValueButton("ProfileSummary", "Summary", TextFont)
	for _, Button in { ScanButton, SummaryButton } do
		Button.Parent = Layer
	end
	local Padding, ReadoutHeight = 8, 64
	local Readout, Update = InventoryValueReadout(Layer, "LISTED VALUE", TextFont)
	Readout.Active = true
	Readout.ZIndex = 12
	local ReservedNameSize = OriginalNameSize
	local function SetValueVisible(Visible: boolean)
		Readout.Visible = Visible
		ScanButton.Text = if Visible then "Hide Value" else "Scan Value"
	end
	SetValueVisible(false)
	local function Close()
		if Readout.Visible then
			SetValueVisible(false)
		end
		Summary.Visible = false
	end
	local function Refresh(ResetScroll: boolean?)
		if not Readout.Visible and not Summary.Visible then
			return
		end
		local Total, Priced, Unpriced, Pending, Entries = ReadProfileInventory(Main, WeaponId, PetId, Values.offers)
		if Readout.Visible then
			Update(Total, Priced, Unpriced, Pending)
		end
		if Summary.Visible then
			Render(Pending == 0, Entries, ResetScroll)
		end
	end
	ScanButton.Activated:Connect(function()
		SetValueVisible(not Readout.Visible)
		if Readout.Visible then
			Refresh()
		end
	end)
	SummaryButton.Activated:Connect(function()
		Summary.Visible = not Summary.Visible
		if Summary.Visible then
			Refresh(true)
		end
	end)
	CloseSummary.Activated:Connect(function()
		Summary.Visible = false
	end)

	local function Align()
		local Position = Title.AbsolutePosition
		local Size = Title.AbsoluteSize
		local Height = math.min(34, math.max(1, Size.Y - 12))
		local ButtonWidth = math.min(110, math.max(1, math.floor(Size.X * 0.22)))
		local Width = 2 * ButtonWidth + Padding
		local Right, Top = Position.X + Size.X - Padding, Position.Y + (Size.Y - Height) / 2
		local ScanLeft = Right - Width
		local ButtonSize = Vector2.new(ButtonWidth, Height)
		PlaceOverlay(SummaryButton, Layer, Vector2.new(Right - ButtonWidth, Top), ButtonSize)
		PlaceOverlay(ScanButton, Layer, Vector2.new(ScanLeft, Top), ButtonSize)
		local Bounds, Origin = Layer.AbsoluteSize, Layer.AbsolutePosition
		local PopupWidth = math.clamp(Bounds.X - 2 * Padding, 1, 168)
		local Left, Upper = Origin.X + Padding, Origin.Y + Padding
		local X = math.clamp(ScanLeft + (ButtonWidth - PopupWidth) / 2, Left,
			math.max(Left, Origin.X + Bounds.X - PopupWidth - Padding))
		local Above = Top - ReadoutHeight - Padding
		local Y = if Above >= Upper then Above else math.clamp(Top + Height + Padding, Upper,
			math.max(Upper, Origin.Y + Bounds.Y - ReadoutHeight - Padding))
		PlaceOverlay(Readout, Layer, Vector2.new(X, Y), Vector2.new(PopupWidth, ReadoutHeight))
		local Show = Screen.Enabled and View.Visible and Main.Visible and Weapons.Visible and Title.Visible
		ScanButton.Visible, SummaryButton.Visible = Show, Show
		if not Show then
			Close()
		end
		PlaceOverlay(Summary, Layer, Grid.AbsolutePosition, Grid.AbsoluteSize)
		if Username and Username:IsA("GuiObject") and OriginalNameSize then
			ReservedNameSize = OriginalNameSize - UDim2.fromOffset(Width + 2 * Padding, 0)
			Username.Size = ReservedNameSize
		end
	end
	local Connections = {
		Title:GetPropertyChangedSignal("AbsolutePosition"):Connect(Align),
		Title:GetPropertyChangedSignal("AbsoluteSize"):Connect(Align),
		Title:GetPropertyChangedSignal("Visible"):Connect(Align),
		Grid:GetPropertyChangedSignal("AbsolutePosition"):Connect(Align),
		Grid:GetPropertyChangedSignal("AbsoluteSize"):Connect(Align),
		Main:GetPropertyChangedSignal("Visible"):Connect(Align),
		Weapons:GetPropertyChangedSignal("Visible"):Connect(Align),
		Layer:GetPropertyChangedSignal("AbsolutePosition"):Connect(Align),
		Layer:GetPropertyChangedSignal("AbsoluteSize"):Connect(Align),
		View:GetPropertyChangedSignal("Visible"):Connect(Align),
		Screen:GetPropertyChangedSignal("Enabled"):Connect(Align),
	}
	local Input = game:GetService("UserInputService")
	table.insert(Connections, Input.InputBegan:Connect(function(Stroke)
		local Type = Stroke.UserInputType
		if not Readout.Visible or (Type ~= Enum.UserInputType.MouseButton1 and Type ~= Enum.UserInputType.Touch) then
			return
		end
		local Pointer = Vector2.new(Stroke.Position.X, Stroke.Position.Y)
		if not PointInside(Pointer, Readout) and not PointInside(Pointer, ScanButton) then
			SetValueVisible(false)
		end
	end))
	local Queued = false
	local function OnCardsChanged()
		if Queued or (not Readout.Visible and not Summary.Visible) then
			return
		end
		Queued = true
		task.defer(function()
			Queued = false
			if Layer.Parent then
				Refresh()
			end
		end)
	end
	for _, Name in { "Weapons", "Pets" } do
		local Category = Main:FindFirstChild(Name)
		local Header = Category and Category:FindFirstChild("Title")
		local Label = Header and Header:FindFirstChild("Username")
		if Label and Label:IsA("TextLabel") then
			table.insert(Connections, Label:GetPropertyChangedSignal("Text"):Connect(Close))
		end
		local Inventory = Category and Category:FindFirstChild("Items")
		local Cards = Inventory and Inventory:FindFirstChild("Container")
		if Cards then
			table.insert(Connections, Cards.DescendantAdded:Connect(OnCardsChanged))
			table.insert(Connections, Cards.DescendantRemoving:Connect(OnCardsChanged))
		end
	end
	Layer.Destroying:Connect(function()
		for _, Connection in Connections do
			Connection:Disconnect()
		end
		local Current = Screen:FindFirstChild("ProfileScanOverlay")
		if Current == nil or Current == Layer then
			if Username and Username:IsA("GuiObject") and OriginalNameSize and Username.Size == ReservedNameSize then
				Username.Size = OriginalNameSize
			end
		end
	end)
	Align()
	return true
end

local function WatchProfileScan(
	Player: Player,
	WeaponId: (GuiObject) -> string?,
	PetId: (GuiObject) -> string?,
	Values: TradeValues,
	TextFont: Font,
	Icons: IconRegistry?
): boolean
	local MarkerName = "TradeUIProfileWatcher"
	local Previous = Player:FindFirstChild(MarkerName)
	if Previous then
		Previous:Destroy()
	end
	local InitialGui = Player:FindFirstChildOfClass("PlayerGui")
	local Legacy = InitialGui and InitialGui:FindFirstChild(MarkerName)
	if Legacy then
		Legacy:Destroy()
	end
	local Watcher = Instance.new("Folder")
	Watcher.Name = MarkerName
	Watcher.Parent = Player
	local PlayerGui: PlayerGui? = nil
	local MountedTitle: Instance? = nil
	local MountedGrid: Instance? = nil
	local MountedLayer: Instance? = nil
	local MountedQuotes: Instance? = nil
	local function Unmount()
		if MountedLayer then
			MountedLayer:Destroy()
		end
		if MountedQuotes then
			MountedQuotes:Destroy()
		end
		MountedLayer, MountedQuotes = nil, nil
	end
	local function Mount(): boolean
		local Screen = PlayerGui and PlayerGui:FindFirstChild("MainGUI")
		local Hud = Screen and Screen:FindFirstChild("Game")
		local View = Hud and Hud:FindFirstChild("ViewProfile")
		local Main = View and View:FindFirstChild("Main")
		local Weapons = Main and Main:FindFirstChild("Weapons")
		local Title = Weapons and Weapons:FindFirstChild("Title")
		local Items = Weapons and Weapons:FindFirstChild("Items")
		local Grid = Items and Items:FindFirstChild("Background")
		if MountedLayer and MountedLayer.Parent ~= Screen then
			Unmount()
		end
		if not Screen or not Screen:IsA("ScreenGui") or not View or not View:IsA("GuiObject") or not Title or not Grid then
			Unmount()
			return false
		end
		if Title == MountedTitle and Grid == MountedGrid and MountedLayer and MountedLayer.Parent == Screen then
			return true
		end
		if not ShowProfileScan(Screen, View, WeaponId, PetId, Values, TextFont, Icons) then
			return false
		end
		MountedTitle, MountedGrid = Title, Grid
		MountedLayer = Screen:FindFirstChild("ProfileScanOverlay")
		MountedQuotes = Screen:FindFirstChild("ProfileQuoteHover")
		return true
	end
	local WatchedParents = { Main = "ViewProfile", Weapons = "Main", Title = "Weapons", Items = "Weapons", Background = "Items" }
	local Queued = false
	local ObserveGui: () -> ()
	local function ScheduleMount()
		if Queued then
			return
		end
		Queued = true
		task.defer(function()
			Queued = false
			if Watcher.Parent == Player then
				ObserveGui()
				Mount()
			end
		end)
	end
	local function OnTreeChanged(Node: Instance)
		local Name = Node.Name
		local Parent = Node.Parent
		local InProfile = Parent and Parent.Name == WatchedParents[Name] and Node:FindFirstAncestor("ViewProfile")
		if Name == "MainGUI" or Name == "ViewProfile" or InProfile or Node == MountedTitle or Node == MountedGrid then
			ScheduleMount()
		end
	end
	local GuiConnections: { RBXScriptConnection } = {}
	local function DisconnectGui()
		for _, Connection in GuiConnections do
			Connection:Disconnect()
		end
		table.clear(GuiConnections)
	end
	ObserveGui = function()
		local Current = Player:FindFirstChildOfClass("PlayerGui")
		if Current == PlayerGui then
			return
		end
		DisconnectGui()
		PlayerGui = Current
		if Current then
			table.insert(GuiConnections, Current.DescendantAdded:Connect(OnTreeChanged))
			table.insert(GuiConnections, Current.DescendantRemoving:Connect(OnTreeChanged))
		end
	end
	local function OnPlayerGuiChanged(Node: Instance)
		if Node:IsA("PlayerGui") then
			ScheduleMount()
		end
	end
	local Connections = {
		Player.ChildAdded:Connect(OnPlayerGuiChanged),
		Player.ChildRemoved:Connect(OnPlayerGuiChanged),
		Player.CharacterAdded:Connect(ScheduleMount),
	}
	Watcher.Destroying:Connect(function()
		for _, Connection in Connections do
			Connection:Disconnect()
		end
		DisconnectGui()
	end)
	ObserveGui()
	return Mount()
end

local function WaitForChild(Parent: Instance, Name: string): Instance
	local Child = Parent:WaitForChild(Name, 5)
	assert(Child, string.format("MM2 trade UI did not load %s.%s", Parent:GetFullName(), Name))
	return Child
end

local function ReplaceInventoryFilter(Search: TextBox, Start: () -> (() -> ()))
	local FilterName = "StopTradeInventoryFilter"
	local Retired: { BindableEvent } = {}
	for _, Name in { "StopTradeSearchGridWatch", "StopExhaustedTradeFilter", FilterName } do
		local Existing = Search:FindFirstChild(Name)
		if Existing and Existing:IsA("BindableEvent") then
			Existing.Name = Name .. "Retiring"
			table.insert(Retired, Existing)
			Existing:Fire()
		end
	end
	local Marker = Instance.new("BindableEvent")
	Marker.Name = FilterName
	Marker.Parent = Search

	if #Retired > 0 then
		task.wait()
		for _, Marker in Retired do
			Marker:Destroy()
		end
	end
	if Search:FindFirstChild(FilterName) ~= Marker then
		return
	end

	local Stop = Start()
	Marker.Event:Connect(function()
		Stop()
		Marker:Destroy()
	end)
end

local function ReadModule(Parent: Instance?, Name: string): any
	local Module = if Parent then Parent:FindFirstChild(Name) else nil
	if Module and Module:IsA("ModuleScript") then
		local Ok, Data = pcall(require, Module)
		if Ok and type(Data) == "table" then
			return Data
		end
	end
	return {}
end

local function ApplyTradeUI(Values: TradeValues)
	assert(type(Values) == "table" and type(Values.day) == "number"
		and type(Values.offers) == "table", "Pass TradeValues.luau built with buildvalues.bat")

	assert(game.PlaceId == 142823291, "Open Murder Mystery 2 before running TradeUI")
	local Player = game:GetService("Players").LocalPlayer
	assert(Player, "Run TradeUI on the Roblox client")
	local PlayerGui = WaitForChild(Player, "PlayerGui")
	local TradeGui = WaitForChild(PlayerGui, "TradeGUI")
	local Container = WaitForChild(TradeGui, "Container")
	local Inventory = WaitForChild(Container, "Items")
	local Trade = WaitForChild(Container, "Trade")
	local Actions = WaitForChild(Trade, "Actions")
	local Accept = WaitForChild(Actions, "Accept")
	local Decline = WaitForChild(Actions, "Decline")
	local Cooldown = WaitForChild(Accept, "Cooldown")
	local WaitLabel = WaitForChild(Cooldown, "Title")
	local SearchTab = WaitForChild(WaitForChild(Inventory, "Tabs"), "Search")
	local SearchContainer = WaitForChild(SearchTab, "Container")
	local Search = WaitForChild(SearchContainer, "SearchText")
	local YourOfferPane = WaitForChild(Trade, "YourOffer")
	local TheirOfferPane = WaitForChild(Trade, "TheirOffer")
	local YourOffer = WaitForChild(YourOfferPane, "Container")
	local TheirOffer = WaitForChild(TheirOfferPane, "Container")
	local MainGui = PlayerGui:FindFirstChild("MainGUI")
	local GameGui = MainGui and MainGui:FindFirstChild("Game")
	local LegacyInventory = GameGui and GameGui:FindFirstChild("Inventory")
	local OwnedInventory = if LegacyInventory and LegacyInventory:IsA("GuiObject") then LegacyInventory else nil
	local CrossPlatform = PlayerGui:FindFirstChild("CrossPlatform")
	local ResponsiveInventory = CrossPlatform and CrossPlatform:FindFirstChild("Inventory")

	assert(TradeGui:IsA("ScreenGui") and Inventory:IsA("GuiObject"), "Unexpected trade inventory")
	assert(Accept:IsA("GuiObject") and Decline:IsA("GuiObject") and WaitLabel:IsA("TextLabel"), "Unexpected trade actions")
	assert(Search:IsA("TextBox") and SearchContainer:IsA("GuiObject") and SearchTab:IsA("GuiObject"), "Unexpected trade search")
	assert(Actions:IsA("GuiObject") and YourOffer:IsA("GuiObject") and TheirOffer:IsA("GuiObject"), "Unexpected trade offers")
	assert(YourOfferPane:IsA("GuiObject") and TheirOfferPane:IsA("GuiObject"), "Unexpected trade offer panes")

	FitTradeInventory(Inventory)
	FitTradeSearch(SearchTab, SearchContainer)
	FitTradeActions(Accept, Decline, WaitLabel)
	FitOfferPanes(Actions, YourOfferPane, TheirOfferPane)

	local Title = YourOfferPane:FindFirstChild("Title")
	local TextFont = if Title and Title:IsA("TextLabel") then Title.FontFace else Font.fromEnum(Enum.Font.SourceSansBold)
	local Storage = game:GetService("ReplicatedStorage")
	local Sync = ReadModule(Storage:FindFirstChild("Database"), "Sync")
	local Aliases = Values.aliases or {}
	local Names, Images = BuildCatalogIndex(Sync, Aliases)
	local Profile = ReadModule(Storage:FindFirstChild("Modules"), "ProfileData")
	local Remotes = Storage:FindFirstChild("Remotes")
	local InventoryRemotes = Remotes and Remotes:FindFirstChild("Inventory")
	local Changed = InventoryRemotes and InventoryRemotes:FindFirstChild("ChangeInventoryItem")
	local InventoryChanged = if Changed and Changed:IsA("RemoteEvent") then Changed else nil
	local Icons = LoadIcons()
	ShowOfferValues(Actions, Accept, YourOffer, TheirOffer, TextFont, Names, Images, Values.offers)
	local function TradeCardId(Card: GuiObject): string?
		local Label, Icon = GetCardFields(Card)
		return ResolveItem(Label, Icon, GetChromaBadge(Card), Names, Images)
	end
	local function GetTradeLists(): { QuoteList }
		local Lists: { QuoteList } = {
			{ Grid = YourOffer, Resolve = TradeCardId, Offer = true },
			{ Grid = TheirOffer, Resolve = TradeCardId, Offer = true },
		}
		for _, Grid in GetInventoryGrids(Inventory) do
			table.insert(Lists, { Grid = Grid, Resolve = TradeCardId })
		end
		return Lists
	end
	ShowItemQuotes(TradeGui, "TradeQuoteHover", { Inventory, YourOffer, TheirOffer }, {}, GetTradeLists, TextFont, Values, Icons)

	local InventoryScan = false
	local WeaponId = BuildItemResolver(Sync, Aliases, "Item")
	local PetId = BuildItemResolver(Sync, Aliases, "Pets")
	if CrossPlatform and CrossPlatform:IsA("ScreenGui") and ResponsiveInventory and ResponsiveInventory:IsA("GuiObject") then
		InventoryScan = ShowInventoryValues(CrossPlatform, ResponsiveInventory, WeaponId, PetId, TextFont, Profile, Sync, InventoryChanged, Values, Icons)
	end
	local ProfileScan = WatchProfileScan(Player, WeaponId, PetId, Values, TextFont, Icons)

	ReplaceInventoryFilter(Search, function()
		return FilterTradeInventory(
			TradeGui, Search, Inventory, YourOffer, Names, Images, Aliases,
			Profile, InventoryChanged, OwnedInventory, ResponsiveInventory
		)
	end)

	return {
		inventoryExpanded = Inventory.Position.Y.Scale == 0 and Inventory.Position.Y.Offset == 0,
		matchingActionButtons = Accept.Position.Y == Decline.Position.Y and Accept.Size == Decline.Size,
		cooldownBanner = WaitLabel.Visible,
		offerValueComparison = Actions:FindFirstChild("TradeOfferValues") ~= nil,
		quoteHover = TradeGui:FindFirstChild("TradeQuoteHover") ~= nil,
		inventoryScan = InventoryScan,
		profileScan = ProfileScan,
		searchPersistence = true,
		hideExhaustedItems = true,
	}
end

return ApplyTradeUI
