import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:path/path.dart' as path;
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import 'package:sqflite/sqflite.dart';

const apiBaseUrl = String.fromEnvironment(
  'FOODLENS_API_URL',
  defaultValue: 'http://10.0.2.2:8000',
);

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await LocalCache.instance.open();
  runApp(const FoodLensApp());
}

class ApiClient {
  Future<Map<String, dynamic>> barcode(String code) async {
    final response = await http.get(Uri.parse('$apiBaseUrl/v1/products/barcode/$code'));
    if (response.statusCode != 200) {
      throw Exception(_message(response));
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> extract(File image) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$apiBaseUrl/v1/labels/extract'),
    )..files.add(await http.MultipartFile.fromPath('image', image.path));
    final streamed = await request.send();
    final response = await http.Response.fromStream(streamed);
    if (response.statusCode != 200) {
      throw Exception(_message(response));
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  Future<List<Map<String, dynamic>>> diary() async {
    final response = await http.get(Uri.parse('$apiBaseUrl/v1/diary/me'));
    if (response.statusCode != 200) {
      throw Exception(_message(response));
    }
    return (jsonDecode(response.body) as List).cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> weeklyPlan({
    required List<String> ingredients,
    required int dailyCalories,
    required String memberName,
    required List<String> allergies,
    required List<String> conditions,
    required List<String> dietaryPreferences,
    required Map<String, double> nutritionLimits,
  }) async {
    final response = await http.post(
      Uri.parse('$apiBaseUrl/v1/meal-plans/weekly'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'ingredients': ingredients,
        'daily_calorie_target': dailyCalories,
        'family_profiles': [
          {
            'id': 'me',
            'name': memberName,
            'allergies': allergies,
            'conditions': conditions,
            'dietary_preferences': dietaryPreferences,
            'nutrition_limits': nutritionLimits,
          }
        ],
      }),
    );
    if (response.statusCode != 200) {
      throw Exception(_message(response));
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> evaluateProduct({
    required Map<String, dynamic> product,
    required String memberName,
    required List<String> allergies,
    required List<String> conditions,
    required List<String> dietaryPreferences,
    required Map<String, double> nutritionLimits,
  }) async {
    return _postJson(
      '/v1/products/evaluate',
      _evaluationPayload(
        product: product,
        memberName: memberName,
        allergies: allergies,
        conditions: conditions,
        dietaryPreferences: dietaryPreferences,
        nutritionLimits: nutritionLimits,
      ),
    );
  }

  Future<Map<String, dynamic>> familyAdvice({
    required Map<String, dynamic> product,
    required String memberName,
    required List<String> allergies,
    required List<String> conditions,
    required List<String> dietaryPreferences,
    required Map<String, double> nutritionLimits,
  }) async {
    return _postJson(
      '/v1/family/advice',
      _evaluationPayload(
        product: product,
        memberName: memberName,
        allergies: allergies,
        conditions: conditions,
        dietaryPreferences: dietaryPreferences,
        nutritionLimits: nutritionLimits,
      ),
    );
  }

  Map<String, dynamic> _evaluationPayload({
    required Map<String, dynamic> product,
    required String memberName,
    required List<String> allergies,
    required List<String> conditions,
    required List<String> dietaryPreferences,
    required Map<String, double> nutritionLimits,
  }) {
    final metadata = (product['product_metadata'] as Map?)?.cast<String, dynamic>() ??
        <String, dynamic>{
          'product_name': product['product_name'],
          'brand': product['brands'],
          'dietary_mark': 'unknown',
          'fssai_license': null,
        };
    final nutrition = (product['nutrition_facts'] as Map?)?.cast<String, dynamic>() ?? {};
    final allergenData = product['allergens'];
    final allergenMap = allergenData is Map ? allergenData.cast<String, dynamic>() : null;
    final declared = allergenMap?['declared_allergens'] ??
        (allergenData is List ? allergenData : const <String>[]);
    final traces = allergenMap?['trace_warnings'] ??
        product['trace_warnings'] ??
        const <String>[];
    return {
      'product': {
        'extraction_confidence': product['extraction_confidence'] ?? 0,
        'product_metadata': metadata,
        'nutrition_facts': nutrition,
        'ingredients_raw': product['ingredients_raw'],
        'ingredients_list': product['ingredients_list'] ?? const [],
        'additive_codes': product['additive_codes'] ?? const [],
        'allergens': {
          'declared_allergens': declared,
          'trace_warnings': traces,
        },
        'unreadable_fields': product['unreadable_fields'] ?? const [],
      },
      'family_profiles': [
        {
          'id': 'me',
          'name': memberName,
          'conditions': conditions,
          'allergies': allergies,
          'dietary_preferences': dietaryPreferences,
          'nutrition_limits': nutritionLimits,
        }
      ],
    };
  }

  Future<Map<String, dynamic>> _postJson(String route, Map<String, dynamic> body) async {
    final response = await http.post(
      Uri.parse('$apiBaseUrl$route'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(body),
    );
    if (response.statusCode != 200) {
      throw Exception(_message(response));
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  Future<http.Response> exportPlan(Map<String, dynamic> plan, String format) async {
    final response = await http.post(
      Uri.parse('$apiBaseUrl/v1/meal-plans/export/$format'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(plan),
    );
    if (response.statusCode != 200) {
      throw Exception(_message(response));
    }
    return response;
  }

  Future<void> logProduct(Map<String, dynamic> product, double quantityG) async {
    final facts = (product['nutrition_facts'] as Map?)?.cast<String, dynamic>() ?? {};
    final response = await http.post(
      Uri.parse('$apiBaseUrl/v1/diary/me'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'product_name': product['product_name'] ?? 'Scanned product',
        'quantity_g': quantityG,
        'energy_kcal': facts['energy_kcal'],
        'protein_g': facts['protein_g'],
        'carbohydrates_g': facts['carbohydrates_g'],
        'total_fat_g': facts['total_fat_g'],
      }),
    );
    if (response.statusCode != 201) {
      throw Exception(_message(response));
    }
  }

  String _message(http.Response response) {
    try {
      final body = jsonDecode(response.body) as Map<String, dynamic>;
      return body['detail']?.toString() ?? 'Request failed (${response.statusCode})';
    } on FormatException {
      return 'Request failed (${response.statusCode})';
    }
  }
}

class LocalCache {
  LocalCache._();
  static final instance = LocalCache._();
  Database? _database;

  Future<void> open() async {
    final base = await getDatabasesPath();
    _database = await openDatabase(
      path.join(base, 'foodlens.db'),
      version: 1,
      onCreate: (db, _) async {
        await db.execute(
          'CREATE TABLE products (barcode TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT NOT NULL)',
        );
      },
    );
  }

  Future<void> saveProduct(String barcode, Map<String, dynamic> product) async {
    await _database!.insert(
      'products',
      {
        'barcode': barcode,
        'payload': jsonEncode(product),
        'updated_at': DateTime.now().toUtc().toIso8601String(),
      },
      conflictAlgorithm: ConflictAlgorithm.replace,
    );
  }

  Future<Map<String, dynamic>?> product(String barcode) async {
    final rows = await _database!.query(
      'products',
      where: 'barcode = ?',
      whereArgs: [barcode],
      limit: 1,
    );
    if (rows.isEmpty) return null;
    return jsonDecode(rows.first['payload'] as String) as Map<String, dynamic>;
  }
}

class FoodLensApp extends StatelessWidget {
  const FoodLensApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'FoodLens',
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF2E6B4E)),
        useMaterial3: true,
      ),
      home: const HomeScreen(),
    );
  }
}

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  final _api = ApiClient();
  final _barcodeController = TextEditingController();
  final _ingredientsController = TextEditingController(text: 'oats, rice, lentils, spinach, yogurt');
  final _calorieController = TextEditingController(text: '2000');
  final _memberController = TextEditingController(text: 'Me');
  final _allergiesController = TextEditingController();
  final _conditionsController = TextEditingController();
  final _preferencesController = TextEditingController();
  final _sodiumLimitController = TextEditingController();
  final _addedSugarLimitController = TextEditingController();
  final _picker = ImagePicker();
  int _tab = 0;
  bool _busy = false;
  String? _error;
  Map<String, dynamic>? _product;
  List<Map<String, dynamic>> _diary = [];
  Map<String, dynamic>? _mealPlan;
  Map<String, dynamic>? _safetyResult;
  Map<String, dynamic>? _familyAdvice;
  final List<Map<String, dynamic>> _comparison = [];

  @override
  void initState() {
    super.initState();
    _refreshDiary();
  }

  @override
  void dispose() {
    _barcodeController.dispose();
    _ingredientsController.dispose();
    _calorieController.dispose();
    _memberController.dispose();
    _allergiesController.dispose();
    _conditionsController.dispose();
    _preferencesController.dispose();
    _sodiumLimitController.dispose();
    _addedSugarLimitController.dispose();
    super.dispose();
  }

  Future<void> _refreshDiary() async {
    try {
      final entries = await _api.diary();
      if (mounted) setState(() => _diary = entries);
    } catch (_) {
      if (mounted) setState(() => _error = 'Diary sync unavailable. Check your API connection.');
    }
  }

  Future<void> _lookup(String code) async {
    final cleaned = code.trim();
    if (cleaned.isEmpty) return;
    setState(() {
      _busy = true;
      _error = null;
      _safetyResult = null;
      _familyAdvice = null;
    });
    try {
      final product = await _api.barcode(cleaned);
      await LocalCache.instance.saveProduct(cleaned, product);
      if (mounted) {
        setState(() {
          _product = product;
          _safetyResult = null;
          _familyAdvice = null;
        });
      }
    } catch (error) {
      final cached = await LocalCache.instance.product(cleaned);
      if (mounted) {
        setState(() {
          _product = cached;
          _safetyResult = null;
          _familyAdvice = null;
          _error = cached == null
              ? error.toString().replaceFirst('Exception: ', '')
              : 'Offline copy shown. Refresh when connected.';
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _scan() async {
    final code = await Navigator.of(context).push<String>(
      MaterialPageRoute(builder: (_) => const BarcodeScannerScreen()),
    );
    if (code != null) {
      await _lookup(code);
    }
  }

  Future<void> _extractLabel() async {
    final image = await _picker.pickImage(source: ImageSource.camera, imageQuality: 90);
    if (image == null) return;
    setState(() {
      _busy = true;
      _error = null;
      _safetyResult = null;
      _familyAdvice = null;
    });
    try {
      final result = await _api.extract(File(image.path));
      if (mounted) {
        setState(() => _product = {
          'product_name': result['product_metadata']?['product_name'] ?? 'Label scan',
          'product_metadata': result['product_metadata'],
          'nutrition_facts': result['nutrition_facts'],
          'ingredients_raw': result['ingredients_raw'],
          'ingredients_list': result['ingredients_list'],
          'allergens': result['allergens'],
          'additive_codes': result['additive_codes'],
          'extraction_confidence': result['extraction_confidence'],
          'unreadable_fields': result['unreadable_fields'],
        });
      }
    } catch (error) {
      if (mounted) setState(() => _error = error.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _logCurrent() async {
    final product = _product;
    if (product == null) return;
    try {
      final facts = (product['nutrition_facts'] as Map?)?.cast<String, dynamic>() ?? {};
      final basis = facts['basis'];
      final double? quantityG = switch (basis) {
        'per_100g' => 100,
        'per_serving' => (facts['serving_size_g'] as num?)?.toDouble(),
        _ => null,
      };
      if (quantityG == null) {
        setState(() => _error = 'Cannot log this item without a known gram-based serving size.');
        return;
      }
      await _api.logProduct(product, quantityG);
      await _refreshDiary();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Added to your diary')),
        );
      }
    } catch (error) {
      if (mounted) setState(() => _error = error.toString().replaceFirst('Exception: ', ''));
    }
  }

  Future<void> _createMealPlan() async {
    final nutritionLimits = _readNutritionLimits();
    if (nutritionLimits == null) return;
    final ingredients = _ingredientsController.text
        .split(',')
        .map((item) => item.trim())
        .where((item) => item.isNotEmpty)
        .toSet()
        .toList();
    final calories = int.tryParse(_calorieController.text.trim());
    if (ingredients.length < 5 || calories == null || calories <= 0) {
      setState(() => _error = 'Enter at least five ingredients and a valid daily calorie target.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _mealPlan = null;
      _familyAdvice = null;
    });
    try {
      final result = await _api.weeklyPlan(
        ingredients: ingredients,
        dailyCalories: calories,
        memberName: _memberController.text.trim().isEmpty ? 'Me' : _memberController.text.trim(),
        allergies: _allergiesController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        conditions: _conditionsController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        dietaryPreferences: _preferencesController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        nutritionLimits: nutritionLimits,
      );
      if (mounted) setState(() => _mealPlan = result);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _evaluateCurrentProduct() async {
    final product = _product;
    if (product == null) return;
    final nutritionLimits = _readNutritionLimits();
    if (nutritionLimits == null) return;
    setState(() {
      _busy = true;
      _error = null;
      _safetyResult = null;
      _familyAdvice = null;
    });
    try {
      final result = await _api.evaluateProduct(
        product: product,
        memberName: _memberController.text.trim().isEmpty ? 'Me' : _memberController.text.trim(),
        allergies: _allergiesController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        conditions: _conditionsController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        dietaryPreferences: _preferencesController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        nutritionLimits: nutritionLimits,
      );
      if (mounted) {
        setState(() {
          _safetyResult = result;
          _familyAdvice = null;
        });
      }
    } catch (error) {
      if (mounted) setState(() => _error = error.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _askFamilyCoach() async {
    final product = _product;
    if (product == null) return;
    final nutritionLimits = _readNutritionLimits();
    if (nutritionLimits == null) return;
    setState(() {
      _busy = true;
      _error = null;
      _familyAdvice = null;
    });
    try {
      final result = await _api.familyAdvice(
        product: product,
        memberName: _memberController.text.trim().isEmpty ? 'Me' : _memberController.text.trim(),
        allergies: _allergiesController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        conditions: _conditionsController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        dietaryPreferences: _preferencesController.text.split(',').map((item) => item.trim()).where((item) => item.isNotEmpty).toList(),
        nutritionLimits: nutritionLimits,
      );
      if (mounted) setState(() => _familyAdvice = result);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _sharePlan(String format) async {
    final plan = _mealPlan;
    if (plan == null) return;
    try {
      final response = await _api.exportPlan(plan, format);
      final directory = await getTemporaryDirectory();
      final file = File(path.join(directory.path, 'foodlens-meal-plan.$format'));
      await file.writeAsBytes(response.bodyBytes, flush: true);
      await Share.shareXFiles(
        [XFile(file.path)],
        text: 'FoodLens 7-day meal plan',
      );
    } catch (error) {
      if (mounted) setState(() => _error = error.toString().replaceFirst('Exception: ', ''));
    }
  }

  Map<String, double>? _readNutritionLimits() {
    final result = <String, double>{};
    final inputs = {
      'sodium_mg': _sodiumLimitController.text,
      'added_sugars_g': _addedSugarLimitController.text,
    };
    for (final entry in inputs.entries) {
      if (entry.value.trim().isEmpty) continue;
      final value = double.tryParse(entry.value.trim());
      if (value == null || !value.isFinite || value < 0) {
        setState(() => _error = 'Nutrition limits must be finite, non-negative numbers.');
        return null;
      }
      result[entry.key] = value;
    }
    return result;
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      _buildScanPage(),
      _buildComparePage(),
      _buildDiaryPage(),
      _buildPlanPage(),
    ];
    return Scaffold(
      appBar: AppBar(title: const Text('FoodLens')),
      body: SafeArea(
        child: _busy
            ? const Center(child: CircularProgressIndicator())
            : ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  if (_error != null) ...[
                    Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
                    const SizedBox(height: 12),
                  ],
                  pages[_tab],
                ],
              ),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (value) => setState(() => _tab = value),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.qr_code_scanner), label: 'Scan'),
          NavigationDestination(icon: Icon(Icons.compare_arrows), label: 'Compare'),
          NavigationDestination(icon: Icon(Icons.menu_book), label: 'Diary'),
          NavigationDestination(icon: Icon(Icons.calendar_month), label: '7-day plan'),
        ],
      ),
    );
  }

  Widget _buildScanPage() => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text('Check a packaged food', style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          const Text('Scan its barcode or photograph the label for structured extraction.'),
          const SizedBox(height: 20),
          FilledButton.icon(
            onPressed: _scan,
            icon: const Icon(Icons.qr_code_scanner),
            label: const Text('Scan barcode'),
          ),
          OutlinedButton.icon(
            onPressed: _extractLabel,
            icon: const Icon(Icons.camera_alt),
            label: const Text('Scan nutrition label'),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _barcodeController,
            keyboardType: TextInputType.number,
            decoration: InputDecoration(
              labelText: 'Enter barcode',
              suffixIcon: IconButton(
                icon: const Icon(Icons.search),
                onPressed: () => _lookup(_barcodeController.text),
              ),
            ),
            onSubmitted: _lookup,
          ),
          if (_product != null) ...[
            const SizedBox(height: 20),
            _productCard(_product!),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: () => setState(() {
                    if (!_comparison.contains(_product)) {
                      _comparison.add(_product!);
                    }
                    _tab = 1;
                  }),
                  icon: const Icon(Icons.compare_arrows),
                  label: const Text('Compare'),
                ),
                FilledButton.tonalIcon(
                  onPressed: _logCurrent,
                  icon: const Icon(Icons.add),
                  label: const Text('Log serving'),
                ),
                OutlinedButton.icon(
                  onPressed: _evaluateCurrentProduct,
                  icon: const Icon(Icons.health_and_safety),
                  label: const Text('Check family flags'),
                ),
              ],
            ),
            if (_safetyResult != null) ...[
              const SizedBox(height: 8),
              _safetyCard(_safetyResult!),
              OutlinedButton.icon(
                onPressed: _askFamilyCoach,
                icon: const Icon(Icons.psychology),
                label: const Text('Ask family nutrition coach'),
              ),
            ],
            if (_familyAdvice != null) ...[
              const SizedBox(height: 8),
              _adviceCard(_familyAdvice!),
            ],
          ],
        ],
      );

  Widget _buildComparePage() => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text('Product comparison', style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          const Text('Add products from Scan. Compare nutrition only on matching serving bases.'),
          if (_comparison.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 30),
              child: Text('No products added yet.'),
            )
          else
            ..._comparison.map(_productCard),
        ],
      );

  Widget _buildDiaryPage() => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text('Food diary', style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
              IconButton(onPressed: _refreshDiary, icon: const Icon(Icons.refresh), tooltip: 'Refresh'),
            ],
          ),
          if (_diary.isEmpty)
            const Text('No logged foods yet.')
          else
            ..._diary.map((entry) => Card(
                  child: ListTile(
                    title: Text(entry['product_name']?.toString() ?? 'Food'),
                    subtitle: Text('${entry['quantity_g']} g'),
                    trailing: Text(
                      entry['energy_kcal'] == null ? '- kcal' : '${entry['energy_kcal']} kcal',
                    ),
                  ),
                )),
        ],
      );

  Widget _buildPlanPage() => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text('7-day meal plan', style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          const Text('Plans use USDA or imported IFCT foods. A coach provider is required.'),
          const SizedBox(height: 16),
          TextField(
            controller: _memberController,
            decoration: const InputDecoration(labelText: 'Family member'),
          ),
          TextField(
            controller: _allergiesController,
            decoration: const InputDecoration(labelText: 'Allergies (comma separated)'),
          ),
          TextField(
            controller: _conditionsController,
            decoration: const InputDecoration(labelText: 'Health conditions (optional)'),
          ),
          TextField(
            controller: _preferencesController,
            decoration: const InputDecoration(
              labelText: 'Dietary preferences (vegetarian, vegan, halal)',
            ),
          ),
          TextField(
            controller: _sodiumLimitController,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: const InputDecoration(labelText: 'Sodium limit on product basis (mg)'),
          ),
          TextField(
            controller: _addedSugarLimitController,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: const InputDecoration(labelText: 'Added-sugar limit on product basis (g)'),
          ),
          TextField(
            controller: _ingredientsController,
            decoration: const InputDecoration(labelText: 'Available ingredients (at least five)'),
          ),
          TextField(
            controller: _calorieController,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(labelText: 'Daily energy target (kcal)'),
          ),
          const SizedBox(height: 12),
          FilledButton.icon(
            onPressed: _createMealPlan,
            icon: const Icon(Icons.auto_awesome),
            label: const Text('Generate 7-day plan'),
          ),
          if (_mealPlan != null) ...[
            const SizedBox(height: 12),
            Text(_mealPlan!['disclaimer']?.toString() ?? 'Nutrition plan'),
            Wrap(
              spacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: () => _sharePlan('csv'),
                  icon: const Icon(Icons.table_view),
                  label: const Text('Export CSV'),
                ),
                OutlinedButton.icon(
                  onPressed: () => _sharePlan('pdf'),
                  icon: const Icon(Icons.picture_as_pdf),
                  label: const Text('Export PDF'),
                ),
              ],
            ),
            ...((_mealPlan!['days'] as List?) ?? const []).map((day) {
              final item = (day as Map).cast<String, dynamic>();
              final meals = (item['meals'] as List?) ?? const [];
              return Card(
                child: ExpansionTile(
                  title: Text('Day ${item['day']} | ${item['verified_energy_kcal']} kcal'),
                  children: meals.map((meal) {
                    final mealData = (meal as Map).cast<String, dynamic>();
                    final foods = (mealData['foods'] as List?) ?? const [];
                    final names = foods.map((food) {
                      final foodData = (food as Map).cast<String, dynamic>();
                      return '${foodData['description']} (${foodData['portion_g']} g)';
                    }).join(', ');
                    return ListTile(
                      title: Text(mealData['name']?.toString() ?? 'Meal'),
                      subtitle: Text(names),
                      trailing: Text('${mealData['verified_energy_kcal']} kcal'),
                    );
                  }).toList(),
                ),
              );
            }),
          ],
        ],
      );

  Widget _productCard(Map<String, dynamic> product) {
    final facts = (product['nutrition_facts'] as Map?)?.cast<String, dynamic>() ?? {};
    final name = product['product_name']?.toString().trim();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(name?.isNotEmpty == true ? name! : 'Product', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
            if (product['brands'] != null) Text(product['brands'].toString()),
            const Divider(),
            Text('Basis: ${facts['basis'] ?? 'not available'}'),
            Text('Energy: ${facts['energy_kcal'] ?? '-'} kcal'),
            Text('Protein: ${facts['protein_g'] ?? '-'} g'),
            Text('Carbohydrates: ${facts['carbohydrates_g'] ?? '-'} g'),
            Text('Sugars: ${facts['total_sugars_g'] ?? '-'} g'),
            Text('Fat: ${facts['total_fat_g'] ?? '-'} g'),
            Text('Sodium: ${facts['sodium_mg'] ?? '-'} mg'),
            if (product['ingredients_raw'] != null) ...[
              const SizedBox(height: 8),
              Text('Ingredients: ${product['ingredients_raw']}'),
            ],
          ],
        ),
      ),
    );
  }

  Widget _safetyCard(Map<String, dynamic> result) {
    final members = (result['family_results'] as List?) ?? const [];
    final additives = (result['additive_matches'] as List?) ?? const [];
    return Card(
      color: Theme.of(context).colorScheme.surfaceContainerHighest,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Deterministic checks', style: TextStyle(fontWeight: FontWeight.bold)),
            ...members.map((entry) {
              final item = (entry as Map).cast<String, dynamic>();
              return ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('${item['member_id']}: ${item['status']}'),
                subtitle: Text((item['flags'] as List? ?? const []).join(', ').isEmpty
                    ? item['reason'].toString()
                    : (item['flags'] as List).join(', ')),
              );
            }),
            if (additives.isNotEmpty)
              Text('Additives: ${additives.map((item) {
                final value = (item as Map).cast<String, dynamic>();
                return '${value['code']}${value['reference_found'] == true ? '' : ' (not in loaded reference data)'}';
              }).join(', ')}'),
            const SizedBox(height: 8),
            const Text('No flagged conflict is not a safety guarantee.'),
          ],
        ),
      ),
    );
  }

  Widget _adviceCard(Map<String, dynamic> advice) {
    final verdicts = (advice['family_member_verdicts'] as List?) ?? const [];
    final breakdown = (advice['additive_breakdown'] as List?) ?? const [];
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Family nutrition coach', style: TextStyle(fontWeight: FontWeight.bold)),
            ...verdicts.map((entry) {
              final item = (entry as Map).cast<String, dynamic>();
              return ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('${item['member_id']}: ${item['status']}'),
                subtitle: Text(item['reason']?.toString() ?? ''),
              );
            }),
            ...breakdown.map((item) => Text('- $item')),
            if (advice['actionable_swap'] != null)
              Text('Alternative: ${advice['actionable_swap']}'),
            Text(advice['disclaimer']?.toString() ?? 'General information, not medical advice.'),
          ],
        ),
      ),
    );
  }
}

class BarcodeScannerScreen extends StatefulWidget {
  const BarcodeScannerScreen({super.key});

  @override
  State<BarcodeScannerScreen> createState() => _BarcodeScannerScreenState();
}

class _BarcodeScannerScreenState extends State<BarcodeScannerScreen> {
  bool _returned = false;

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Scan barcode')),
        body: MobileScanner(
          onDetect: (capture) {
            if (_returned) return;
            final code = capture.barcodes
                .map((barcode) => barcode.rawValue)
                .whereType<String>()
                .firstOrNull;
            if (code != null) {
              _returned = true;
              Navigator.of(context).pop(code);
            }
          },
        ),
      );
}

extension<T> on Iterable<T> {
  T? get firstOrNull => isEmpty ? null : first;
}
